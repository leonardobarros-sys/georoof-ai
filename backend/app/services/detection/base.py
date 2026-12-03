from abc import ABC, abstractmethod
from dataclasses import dataclass
import numpy as np
from shapely.geometry import Polygon


@dataclass
class TileDetection:
    """Detecção de telhado/edificação individual em coordenadas de pixel (x=coluna, y=linha)."""

    polygon_px: Polygon
    confidence: float
    class_name: str = "roof"
    refined_by_sam: bool = False


class RoofDetector(ABC):
    """Interface abstrata para modelos de segmentação de instâncias de telhados/edifícios, projetada para ser conectável (pluggable)."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Identificador legível por humanos do modelo de detecção carregado."""

    @property
    @abstractmethod
    def model_version(self) -> str:
        """Versão ou tag de checkpoint do modelo de detecção carregado."""

    @property
    @abstractmethod
    def device_label(self) -> str:
        """Rótulo do dispositivo de execução (por exemplo, 'cpu', 'cuda')."""

    @abstractmethod
    def detect_tile(
        self,
        rgb_tile: np.ndarray,
        confidence_threshold: float,
        refine_with_sam: bool = False,
    ) -> list[TileDetection]:
        """
        Execute a detecção de telhados/edificações em um *tile* (bloco) numpy RGB de dimensões HxWx3 e tipo uint8.
        Retorna polígonos nas coordenadas de pixel do *tile* (coluna, linha).
        """
