from abc import ABC, abstractmethod
from dataclasses import dataclass
import numpy as np
from shapely.geometry import Polygon


@dataclass
class TileDetection:
    """Single roof/building detection in tile pixel coordinates (x=col, y=row)."""

    polygon_px: Polygon
    confidence: float
    class_name: str = "roof"
    refined_by_sam: bool = False


class RoofDetector(ABC):
    """Abstract interface for pluggable roof/building instance segmentation models."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Human-readable identifier of the loaded detection model."""

    @property
    @abstractmethod
    def model_version(self) -> str:
        """Version or checkpoint tag of the loaded detection model."""

    @property
    @abstractmethod
    def device_label(self) -> str:
        """Execution device label (e.g. 'cpu', 'cuda')."""

    @abstractmethod
    def detect_tile(
        self,
        rgb_tile: np.ndarray,
        confidence_threshold: float,
        refine_with_sam: bool = False,
    ) -> list[TileDetection]:
        """
        Run roof/building detection on an HxWx3 uint8 RGB numpy tile.
        Returns polygons in tile pixel coordinates (col, row).
        """
