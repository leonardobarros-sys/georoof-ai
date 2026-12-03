import logging
import math
import os
import threading
import urllib.request
from pathlib import Path
from typing import Any
import numpy as np
from PIL import Image
from rasterio.features import shapes as rasterio_shapes
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, box, shape
from shapely.validation import make_valid
from app.core.config import settings
from app.services.detection.base import RoofDetector, TileDetection

logger = logging.getLogger(__name__)

MIN_PIXEL_AREA = 16.0
DOWNLOAD_CHUNK_BYTES = 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 240
SAM_MIN_IOU_WITH_YOLO = 0.35
SAM_MAX_AREA_EXPANSION = 2.2

_sam_lock = threading.Lock()
_sam_singleton: Any = None
_sam_failed: bool = False


def _download_file_atomically(url: str, target_path: Path, label: str) -> Path:
    if target_path.exists() and target_path.stat().st_size > 0:
        return target_path

    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f"{target_path.name}.{os.getpid()}.tmp")
    logger.info("Downloading %s from %s to %s", label, url, target_path)

    req = urllib.request.Request(url, headers={"User-Agent": "GeoRoof-AI/0.4.1"})
    try:
        with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_SECONDS) as resp:
            with tmp_path.open("wb") as out_file:
                while True:
                    chunk = resp.read(DOWNLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    out_file.write(chunk)

        if not tmp_path.exists() or tmp_path.stat().st_size == 0:
            raise RuntimeError(f"Downloaded weights file for {label} is empty.")

        os.replace(tmp_path, target_path)
        logger.info("Downloaded %s successfully (%s bytes).", label, target_path.stat().st_size)
        return target_path
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _extract_valid_polygons(geom: Any, clip_box: Polygon | None = None) -> list[Polygon]:
    """Repair geometry topology and extract valid 2D Polygon components >= MIN_PIXEL_AREA."""
    if geom is None or geom.is_empty:
        return []
    try:
        if not geom.is_valid:
            geom = make_valid(geom)
    except Exception:
        try:
            geom = geom.buffer(0)
        except Exception:
            return []

    if clip_box is not None:
        try:
            geom = geom.intersection(clip_box)
        except Exception:
            pass

    polygons: list[Polygon] = []

    def _collect(part: Any) -> None:
        if part is None or part.is_empty:
            return
        if isinstance(part, Polygon):
            if part.is_valid and part.area >= MIN_PIXEL_AREA:
                polygons.append(part)
        elif isinstance(part, (MultiPolygon, GeometryCollection)):
            for sub in part.geoms:
                _collect(sub)

    _collect(geom)
    return polygons


def _mask_array_to_polygons(
    mask_2d: np.ndarray,
    img_w: int,
    img_h: int,
    clip_box: Polygon,
) -> list[Polygon]:
    bin_mask = (mask_2d > 0.5).astype(np.uint8)
    mh, mw = bin_mask.shape[:2]
    if (mh, mw) != (img_h, img_w):
        resized = Image.fromarray(bin_mask * 255, mode="L").resize(
            (img_w, img_h), resample=Image.NEAREST
        )
        bin_mask = (np.asarray(resized, dtype=np.uint8) > 127).astype(np.uint8)

    if not np.any(bin_mask):
        return []

    polys: list[Polygon] = []
    for geom_dict, val in rasterio_shapes(bin_mask, mask=bin_mask == 1):
        if val != 1:
            continue
        polys.extend(_extract_valid_polygons(shape(geom_dict), clip_box=clip_box))
    return polys


def _get_mobile_sam_model() -> Any | None:
    global _sam_singleton, _sam_failed
    if _sam_singleton is not None:
        return _sam_singleton
    if _sam_failed:
        return None
    with _sam_lock:
        if _sam_singleton is not None:
            return _sam_singleton
        if _sam_failed:
            return None
        try:
            sam_path = Path(settings.detector_sam_model_path)
            _download_file_atomically(settings.detector_sam_model_url, sam_path, "MobileSAM weights")
            from ultralytics import SAM

            logger.info("Loading MobileSAM contour refiner from %s", sam_path)
            _sam_singleton = SAM(str(sam_path))
            return _sam_singleton
        except Exception as exc:
            logger.warning("MobileSAM refiner unavailable; falling back to YOLO masks: %s", exc)
            _sam_failed = True
            return None


class YoloBuildingDetector(RoofDetector):
    """YOLOv8/YOLO11 instance-segmentation detector (.pt or .onnx) with optional MobileSAM refinement."""

    def __init__(
        self,
        model_path: str | None = None,
        model_url: str | None = None,
        model_name: str | None = None,
        model_version: str | None = None,
        device_preference: str | None = None,
    ) -> None:
        self._model_path = Path(model_path or settings.detector_model_path)
        self._model_url = model_url if model_url is not None else settings.detector_model_url
        self._model_name = model_name or settings.detector_model_name
        self._model_version = model_version or settings.detector_model_version
        self._device_preference = (device_preference or settings.detector_device or "auto").strip().lower()
        self._device: str | None = None
        self._model: Any = None
        self._lock = threading.Lock()

    def _resolve_device(self) -> str:
        if self._device is not None:
            return self._device
        import torch

        if settings.detector_cpu_threads > 0:
            try:
                torch.set_num_threads(int(settings.detector_cpu_threads))
            except Exception:
                pass

        pref = self._device_preference
        if pref == "auto":
            self._device = "cuda" if torch.cuda.is_available() else "cpu"
        elif pref.startswith("cuda"):
            if torch.cuda.is_available():
                self._device = pref
            else:
                logger.warning("CUDA requested (%s) but unavailable; falling back to CPU.", pref)
                self._device = "cpu"
        else:
            self._device = pref
        return self._device

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def model_version(self) -> str:
        return self._model_version

    @property
    def device_label(self) -> str:
        return self._resolve_device()

    def _download_weights_if_missing(self) -> Path:
        if self._model_path.exists() and self._model_path.stat().st_size > 0:
            return self._model_path
        if not self._model_url:
            raise FileNotFoundError(
                f"Arquivo de pesos customizado não encontrado em {self._model_path}."
            )
        return _download_file_atomically(self._model_url, self._model_path, self._model_name)

    def _ensure_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            weights_path = self._download_weights_if_missing()
            device = self._resolve_device()
            from ultralytics import YOLO

            logger.info("Loading YOLO roof segmentation model %s on device=%s", weights_path, device)
            # task='segment' guarantees smooth loading of exported .onnx / OpenVINO custom weights too
            self._model = YOLO(str(weights_path), task="segment")
            return self._model

    def _run_sam_box_refinement(
        self,
        pil_img: Image.Image,
        bboxes_xyxy: np.ndarray,
        device: str,
    ) -> np.ndarray | None:
        if bboxes_xyxy is None or len(bboxes_xyxy) == 0:
            return None
        sam_model = _get_mobile_sam_model()
        if sam_model is None:
            return None
        try:
            sam_results = sam_model.predict(
                source=pil_img,
                bboxes=bboxes_xyxy.tolist(),
                device=device,
                verbose=False,
            )
            if not sam_results:
                return None
            sam_masks = getattr(sam_results[0], "masks", None)
            if sam_masks is None or getattr(sam_masks, "data", None) is None:
                return None
            return sam_masks.data.detach().cpu().numpy()
        except Exception as exc:
            logger.warning("MobileSAM refinement failed on tile; keeping YOLO masks: %s", exc)
            return None

    def detect_tile(
        self,
        rgb_tile: np.ndarray,
        confidence_threshold: float,
        refine_with_sam: bool = False,
    ) -> list[TileDetection]:
        if rgb_tile is None or rgb_tile.ndim != 3 or rgb_tile.shape[2] < 3:
            return []

        img_h, img_w = int(rgb_tile.shape[0]), int(rgb_tile.shape[1])
        if img_h < 8 or img_w < 8:
            return []

        tile_rgb = rgb_tile[:, :, :3]
        if tile_rgb.dtype != np.uint8:
            tile_rgb = np.clip(tile_rgb, 0, 255).astype(np.uint8)

        model = self._ensure_model()
        device = self._resolve_device()

        pil_img = Image.fromarray(np.ascontiguousarray(tile_rgb), mode="RGB")
        imgsz = max(32, int(math.ceil(max(img_h, img_w) / 32.0) * 32))

        results = model.predict(
            source=pil_img,
            conf=float(confidence_threshold),
            iou=0.45,
            imgsz=imgsz,
            device=device,
            verbose=False,
            retina_masks=True,
        )
        if not results:
            return []

        result = results[0]
        if result.boxes is None or len(result.boxes) == 0 or result.masks is None:
            return []

        confs = result.boxes.conf.detach().cpu().numpy()
        cls_ids = result.boxes.cls.detach().cpu().numpy()
        xyxy_boxes = result.boxes.xyxy.detach().cpu().numpy()
        names_map = getattr(result, "names", None) or getattr(model, "names", {}) or {}
        tile_clip = box(0.0, 0.0, float(img_w), float(img_h))

        masks_data = getattr(result.masks, "data", None)
        masks_np = masks_data.detach().cpu().numpy() if masks_data is not None else None
        masks_xy = getattr(result.masks, "xy", None)

        sam_masks_np = (
            self._run_sam_box_refinement(pil_img, xyxy_boxes, device)
            if refine_with_sam
            else None
        )

        detections: list[TileDetection] = []
        num_instances = len(confs)

        for idx in range(num_instances):
            conf = float(confs[idx])
            cls_id = int(cls_ids[idx]) if idx < len(cls_ids) else 0
            raw_name = names_map.get(cls_id, "roof") if isinstance(names_map, dict) else "roof"
            class_name = str(raw_name or "roof")

            yolo_polys: list[Polygon] = []
            if masks_np is not None and idx < masks_np.shape[0]:
                yolo_polys = _mask_array_to_polygons(masks_np[idx], img_w, img_h, tile_clip)

            if not yolo_polys and masks_xy is not None and idx < len(masks_xy):
                pts = masks_xy[idx]
                if pts is not None and len(pts) >= 3:
                    try:
                        yolo_polys = _extract_valid_polygons(Polygon(pts), clip_box=tile_clip)
                    except Exception:
                        pass

            chosen_polys = yolo_polys
            used_sam = False

            if sam_masks_np is not None and idx < sam_masks_np.shape[0] and yolo_polys:
                sam_polys = _mask_array_to_polygons(sam_masks_np[idx], img_w, img_h, tile_clip)
                if sam_polys:
                    best_sam = max(sam_polys, key=lambda p: p.area)
                    best_yolo = max(yolo_polys, key=lambda p: p.area)
                    try:
                        inter = float(best_sam.intersection(best_yolo).area)
                        union = float(best_sam.area + best_yolo.area - inter)
                        iou = inter / union if union > 0 else 0.0
                        if (
                            iou >= SAM_MIN_IOU_WITH_YOLO
                            and best_sam.area <= best_yolo.area * SAM_MAX_AREA_EXPANSION
                        ):
                            chosen_polys = [best_sam]
                            used_sam = True
                    except Exception:
                        pass

            for poly in chosen_polys:
                detections.append(
                    TileDetection(
                        polygon_px=poly,
                        confidence=conf,
                        class_name=class_name,
                        refined_by_sam=used_sam,
                    )
                )

        return detections
