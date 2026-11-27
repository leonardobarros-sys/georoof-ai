from dataclasses import dataclass
from typing import Literal

AnalysisProfileName = Literal["fast", "balanced", "high_precision"]


@dataclass(frozen=True)
class AnalysisProfileSpec:
    name: AnalysisProfileName
    label: str
    model_tier: Literal["fast", "balanced"]
    default_confidence: float
    target_gsd_scales: tuple[float, ...]
    use_sam_refiner: bool


ANALYSIS_PROFILES: dict[AnalysisProfileName, AnalysisProfileSpec] = {
    "fast": AnalysisProfileSpec(
        name="fast",
        label="Rápido",
        model_tier="fast",
        default_confidence=0.40,
        target_gsd_scales=(0.22,),
        use_sam_refiner=False,
    ),
    "balanced": AnalysisProfileSpec(
        name="balanced",
        label="Balanceado",
        model_tier="balanced",
        default_confidence=0.35,
        target_gsd_scales=(0.16,),
        use_sam_refiner=False,
    ),
    "high_precision": AnalysisProfileSpec(
        name="high_precision",
        label="Alta Precisão",
        model_tier="balanced",
        default_confidence=0.28,
        target_gsd_scales=(0.12, 0.22),
        use_sam_refiner=True,
    ),
}


def resolve_analysis_profile(profile_name: str | None) -> AnalysisProfileSpec:
    key = (profile_name or "balanced").strip().lower()
    if key in ANALYSIS_PROFILES:
        return ANALYSIS_PROFILES[key]  # type: ignore[index]
    return ANALYSIS_PROFILES["balanced"]
