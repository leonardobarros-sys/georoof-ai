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
DOWNLOAD_TIMEOUT_SECONDS = 180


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


class YoloBuildingDetector(RoofDetector):
    """YOLOv8 instance-segmentation detector for aerial roof/building footprints."""

    def __init__(
        self,
        model_path: str | None = None,
        model_url: str | None = None,
        model_name: str | None = None,
        model_version: str | None = None,
        device_preference: str | None = None,
    ) -> None:
        self._model_path = Path(model_path or settings.detector_model_path)
        self._model_url = model_url or settings.detector_model_url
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

        self._model_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._model_path.with_name(f"{self._model_path.name}.{os.getpid()}.tmp")
        logger.info("Downloading YOLO roof segmentation weights from %s to %s", self._model_url, self._model_path)

        req = urllib.request.Request(
            self._model_url,
            headers={"User-Agent": "GeoRoof-AI/0.4"},
        )
        try:
            with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_SECONDS) as resp:
                with tmp_path.open("wb") as out_file:
                    while True:
                        chunk = resp.read(DOWNLOAD_CHUNK_BYTES)
                        if not chunk:
                            break
                        out_file.write(chunk)

            if not tmp_path.exists() or tmp_path.stat().st_size == 0:
                raise RuntimeError("Downloaded model weights file is empty.")

            os.replace(tmp_path, self._model_path)
            logger.info(
                "Downloaded YOLO weights successfully (%s bytes).",
                self._model_path.stat().st_size,
            )
            return self._model_path
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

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
            self._model = YOLO(str(weights_path))
            return self._model

    def detect_tile(self, rgb_tile: np.ndarray, confidence_threshold: float) -> list[TileDetection]:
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

        # Pass PIL RGB image directly so Ultralytics handles channel order without RGB/BGR ambiguity.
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
        names_map = getattr(result, "names", None) or getattr(model, "names", {}) or {}
        tile_clip = box(0.0, 0.0, float(img_w), float(img_h))

        masks_data = getattr(result.masks, "data", None)
        masks_np = masks_data.detach().cpu().numpy() if masks_data is not None else None
        masks_xy = getattr(result.masks, "xy", None)

        detections: list[TileDetection] = []
        num_instances = len(confs)

        for idx in range(num_instances):
            conf = float(confs[idx])
            cls_id = int(cls_ids[idx]) if idx < len(cls_ids) else 0
            raw_name = names_map.get(cls_id, "roof") if isinstance(names_map, dict) else "roof"
            class_name = str(raw_name or "roof")

            instance_polys: list[Polygon] = []

            if masks_np is not None and idx < masks_np.shape[0]:
                bin_mask = (masks_np[idx] > 0.5).astype(np.uint8)
                mh, mw = bin_mask.shape[:2]
                if (mh, mw) != (img_h, img_w):
                    resized = Image.fromarray(bin_mask * 255, mode="L").resize(
                        (img_w, img_h), resample=Image.NEAREST
                    )
                    bin_mask = (np.asarray(resized, dtype=np.uint8) > 127).astype(np.uint8)

                if np.any(bin_mask):
                    for geom_dict, val in rasterio_shapes(bin_mask, mask=bin_mask == 1):
                        if val != 1:
                            continue
                        poly_geom = shape(geom_dict)
                        instance_polys.extend(_extract_valid_polygons(poly_geom, clip_box=tile_clip))

            if not instance_polys and masks_xy is not None and idx < len(masks_xy):
                pts = masks_xy[idx]
                if pts is not None and len(pts) >= 3:
                    try:
                        poly_geom = Polygon(pts)
                        instance_polys.extend(_extract_valid_polygons(poly_geom, clip_box=tile_clip))
                    except Exception:
                        pass

            for poly in instance_polys:
                detections.append(
                    TileDetection(
                        polygon_px=poly,
                        confidence=conf,
                        class_name=class_name,
                    )
                )

        return detections
