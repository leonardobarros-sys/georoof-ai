from app.services.detection.base import RoofDetector, TileDetection
from app.services.detection.factory import get_roof_detector
from app.services.detection.pipeline import (
    ResolutionEligibilityError,
    compute_geodesic_metrics,
    normalize_polygon_4326,
    run_tiled_roof_detection,
    validate_image_resolution,
)
from app.services.detection.profiles import (
    ANALYSIS_PROFILES,
    AnalysisProfileName,
    AnalysisProfileSpec,
    resolve_analysis_profile,
)

__all__ = [
    "ANALYSIS_PROFILES",
    "AnalysisProfileName",
    "AnalysisProfileSpec",
    "ResolutionEligibilityError",
    "RoofDetector",
    "TileDetection",
    "compute_geodesic_metrics",
    "get_roof_detector",
    "normalize_polygon_4326",
    "resolve_analysis_profile",
    "run_tiled_roof_detection",
    "validate_image_resolution",
]
