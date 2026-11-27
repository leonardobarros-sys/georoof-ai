import json
import logging
import threading
from pathlib import Path
from typing import Any
import cv2
import numpy as np
import onnxruntime as ort
from rasterio.features import shapes as rasterio_shapes
from shapely.geometry import Polygon, box, shape
from shapely.validation import make_valid
from app.core.config import settings
from app.services.detection.base import RoofDetector, TileDetection

logger = logging.getLogger(__name__)

DEFAULT_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
DEFAULT_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class SemanticOnnxRoofDetector(RoofDetector):
    """
    Semantic segmentation roof detector powered by ONNX Runtime (U-Net++ trained on RTX 5060).
    Supports seamless probability-map tiling (zero tile cuts) and fast AVX2 CPU inference on Intel Xeon.
    """

    def __init__(
        self,
        model_path: str | None = None,
        model_name: str | None = None,
        model_version: str | None = None,
    ) -> None:
        self._model_path = Path(model_path or settings.detector_semantic_model_path)
        self._meta = self._load_sidecar_meta()
        self._model_name = model_name or str(
            self._meta.get("model_name") or settings.detector_semantic_model_name
        )
        self._model_version = model_version or str(
            self._meta.get("model_version") or settings.detector_semantic_model_version
        )
        self._img_size = int(self._meta.get("img_size") or 384)
        self._mean = np.array(self._meta.get("mean") or DEFAULT_MEAN, dtype=np.float32)
        self._std = np.array(self._meta.get("std") or DEFAULT_STD, dtype=np.float32)
        self._session: ort.InferenceSession | None = None
        self._input_name = "image"
        self._output_name = "logits"
        self._device_label = "cpu"
        self._lock = threading.Lock()

    def _load_sidecar_meta(self) -> dict[str, Any]:
        meta_path = self._model_path.with_suffix(".json")
        if meta_path.exists():
            try:
                return json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def model_version(self) -> str:
        return self._model_version

    @property
    def device_label(self) -> str:
        return self._device_label

    @property
    def input_size(self) -> int:
        return self._img_size

    def _ensure_session(self) -> ort.InferenceSession:
        if self._session is not None:
            return self._session
        with self._lock:
            if self._session is not None:
                return self._session
            if not self._model_path.exists():
                raise FileNotFoundError(
                    f"Modelo semântico ONNX não encontrado em {self._model_path}."
                )

            sess_opts = ort.SessionOptions()
            sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            if settings.detector_cpu_threads > 0:
                sess_opts.intra_op_num_threads = int(settings.detector_cpu_threads)

            available = ort.get_available_providers()
            pref = (settings.detector_device or "auto").strip().lower()
            if pref != "cpu" and "CUDAExecutionProvider" in available:
                providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
                self._device_label = "cuda"
            else:
                providers = ["CPUExecutionProvider"]
                self._device_label = "cpu"

            logger.info(
                "Loading Semantic ONNX roof model %s (providers=%s)", self._model_path, providers
            )
            self._session = ort.InferenceSession(
                str(self._model_path),
                sess_options=sess_opts,
                providers=providers,
            )
            self._input_name = self._session.get_inputs()[0].name
            self._output_name = self._session.get_outputs()[0].name
            return self._session

    def _infer_single(self, session: ort.InferenceSession, rgb_resized: np.ndarray) -> np.ndarray:
        x = rgb_resized.astype(np.float32) / 255.0
        x = (x - self._mean) / self._std
        nchw = np.transpose(x, (2, 0, 1))[np.newaxis, ...].astype(np.float32)
        logits = session.run([self._output_name], {self._input_name: nchw})[0]
        logits_2d = np.squeeze(logits)
        # Numerically stable sigmoid
        clipped = np.clip(logits_2d, -30.0, 30.0)
        return (1.0 / (1.0 + np.exp(-clipped))).astype(np.float32)

    def predict_probability_tile(self, rgb_tile: np.ndarray, tta: bool = False) -> np.ndarray:
        """
        Return a float32 HxW roof probability map in [0, 1] matching rgb_tile's spatial size.
        When tta=True, averages 4 dihedral orientations (orig, hflip, vflip, rot90) for smoother edges.
        """
        img_h, img_w = int(rgb_tile.shape[0]), int(rgb_tile.shape[1])
        if img_h < 8 or img_w < 8:
            return np.zeros((img_h, img_w), dtype=np.float32)

        tile_rgb = rgb_tile[:, :, :3]
        if tile_rgb.dtype != np.uint8:
            tile_rgb = np.clip(tile_rgb, 0, 255).astype(np.uint8)

        session = self._ensure_session()
        target = self._img_size
        resized = (
            cv2.resize(tile_rgb, (target, target), interpolation=cv2.INTER_LINEAR)
            if (img_h != target or img_w != target)
            else tile_rgb
        )

        if not tta:
            prob_small = self._infer_single(session, resized)
        else:
            p0 = self._infer_single(session, resized)
            p1 = np.fliplr(self._infer_single(session, np.fliplr(resized)))
            p2 = np.flipud(self._infer_single(session, np.flipud(resized)))
            p3 = np.rot90(self._infer_single(session, np.rot90(resized, 1)), 3)
            prob_small = (p0 + p1 + p2 + p3) * 0.25

        if (img_h, img_w) != (target, target):
            return cv2.resize(prob_small, (img_w, img_h), interpolation=cv2.INTER_LINEAR).astype(
                np.float32
            )
        return prob_small

    def detect_tile(
        self,
        rgb_tile: np.ndarray,
        confidence_threshold: float,
        refine_with_sam: bool = False,
    ) -> list[TileDetection]:
        """Fallback tile-level vectorization implementing RoofDetector interface."""
        prob = self.predict_probability_tile(rgb_tile, tta=refine_with_sam)
        img_h, img_w = prob.shape[:2]
        bin_mask = (prob >= float(confidence_threshold)).astype(np.uint8)
        if not np.any(bin_mask):
            return []

        clip_box = box(0.0, 0.0, float(img_w), float(img_h))
        detections: list[TileDetection] = []
        for geom_dict, val in rasterio_shapes(bin_mask, mask=bin_mask == 1):
            if val != 1:
                continue
            geom = shape(geom_dict)
            if not geom.is_valid:
                geom = make_valid(geom)
            geom = geom.intersection(clip_box)
            if isinstance(geom, Polygon) and geom.area >= 16.0:
                minx, miny, maxx, maxy = geom.bounds
                sub = prob[
                    max(0, int(miny)) : min(img_h, int(np.ceil(maxy))),
                    max(0, int(minx)) : min(img_w, int(np.ceil(maxx))),
                ]
                conf = float(np.mean(sub[sub >= confidence_threshold])) if sub.size else confidence_threshold
                detections.append(
                    TileDetection(polygon_px=geom, confidence=min(1.0, max(0.0, conf)), class_name="roof")
                )
        return detections
