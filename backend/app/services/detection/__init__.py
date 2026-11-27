from app.services.detection.base import RoofDetector, TileDetection
from app.services.detection.factory import get_roof_detector
from app.services.detection.pipeline import (
    ResolutionEligibilityError,
    compute_geodesic_metrics,
    normalize_polygon_4326,
    run_tiled_roof_detection,
    validate_image_resolution,
)

__all__ = [
    "RoofDetector",
    "TileDetection",
    "get_roof_detector",
    "ResolutionEligibilityError",
    "validate_image_resolution",
    "compute_geodesic_metrics",
    "normalize_polygon_4326",
    "run_tiled_roof_detection",
]
