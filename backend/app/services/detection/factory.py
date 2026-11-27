from functools import lru_cache
from app.core.config import settings
from app.services.detection.base import RoofDetector
from app.services.detection.yolo_detector import YoloBuildingDetector


@lru_cache(maxsize=4)
def _build_detector(engine_name: str) -> RoofDetector:
    if engine_name in {"yolo", "yolov8", "yolo-seg"}:
        return YoloBuildingDetector()
    raise ValueError(f"Motor de detecção de telhados não suportado: '{engine_name}'.")


def get_roof_detector(engine: str | None = None) -> RoofDetector:
    """Return a process-cached RoofDetector instance so model weights stay warm in worker RAM."""
    selected = (engine or settings.detector_engine or "yolo").strip().lower()
    return _build_detector(selected)
