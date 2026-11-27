from functools import lru_cache
from pathlib import Path
from app.core.config import settings
from app.services.detection.base import RoofDetector
from app.services.detection.profiles import resolve_analysis_profile
from app.services.detection.yolo_detector import YoloBuildingDetector


@lru_cache(maxsize=6)
def _build_detector(engine_name: str, model_tier: str, custom_path: str) -> RoofDetector:
    if engine_name not in {"yolo", "yolov8", "yolo-seg", "yolo11"}:
        raise ValueError(f"Motor de detecção de telhados não suportado: '{engine_name}'.")

    if custom_path and Path(custom_path).exists():
        return YoloBuildingDetector(
            model_path=custom_path,
            model_url="",
            model_name=settings.detector_custom_model_name,
            model_version=settings.detector_custom_model_version,
        )

    if model_tier == "balanced":
        return YoloBuildingDetector(
            model_path=settings.detector_medium_model_path,
            model_url=settings.detector_medium_model_url,
            model_name=settings.detector_medium_model_name,
            model_version=settings.detector_medium_model_version,
        )

    return YoloBuildingDetector(
        model_path=settings.detector_model_path,
        model_url=settings.detector_model_url,
        model_name=settings.detector_model_name,
        model_version=settings.detector_model_version,
    )


def get_roof_detector(
    engine: str | None = None,
    analysis_profile: str | None = None,
) -> RoofDetector:
    """Return a process-cached RoofDetector instance for the selected profile or custom weights."""
    selected = (engine or settings.detector_engine or "yolo").strip().lower()
    profile = resolve_analysis_profile(analysis_profile)
    custom_path = (settings.detector_custom_model_path or "").strip()
    return _build_detector(selected, profile.model_tier, custom_path)
