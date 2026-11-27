from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg2://georoof:change_this_password@db:5432/georoof"
    redis_url: str = "redis://redis:6379/0"
    storage_dir: str = "/app/storage"
    max_upload_mb: int = 500
    cors_origins: str = "http://localhost:5173"
    job_soft_timeout_seconds: int = 600
    job_hard_timeout_seconds: int = 660
    job_max_retries: int = 2
    job_orphan_timeout_seconds: int = 900

    # Roof detection AI settings (Stage D4)
    detector_engine: str = "yolo"
    detector_device: str = "auto"  # auto | cpu | cuda
    detector_model_name: str = "yolov8s-building-seg"
    detector_model_version: str = "keremberke-v1"
    detector_model_url: str = (
        "https://huggingface.co/keremberke/yolov8s-building-segmentation/resolve/main/best.pt"
    )
    detector_model_path: str = "/app/storage/models/yolov8s-building-seg.pt"
    detector_tile_size: int = 1024
    detector_tile_overlap: int = 128
    detector_target_gsd_m: float = 0.20
    detector_max_gsd_m: float = 1.0
    detector_recommended_gsd_m: float = 0.30
    detector_default_confidence: float = 0.35
    detector_default_min_area_m2: float = 4.0
    detector_iou_nms_threshold: float = 0.35

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
Path(settings.storage_dir).mkdir(parents=True, exist_ok=True)
(Path(settings.storage_dir) / "models").mkdir(parents=True, exist_ok=True)
