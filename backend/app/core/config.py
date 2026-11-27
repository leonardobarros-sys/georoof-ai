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

    # Roof detection AI settings (Stage D4 / v0.4.3)
    detector_engine: str = "auto"  # auto | semantic_onnx | yolo
    detector_device: str = "auto"  # auto | cpu | cuda
    detector_cpu_threads: int = 0  # 0 = auto (PyTorch/ONNX default)

    # Trained semantic segmentation ONNX model (Option A — default in 'auto' when file exists)
    detector_semantic_model_path: str = "/app/storage/models/georoof-semantic-v1.onnx"
    detector_semantic_model_name: str = "georoof-unetpp-resnet34"
    detector_semantic_model_version: str = "semantic-v1"
    detector_semantic_threshold: float = 0.45

    # Fast tier model (YOLOv8s)
    detector_model_name: str = "yolov8s-building-seg"
    detector_model_version: str = "keremberke-v1"
    detector_model_url: str = (
        "https://huggingface.co/keremberke/yolov8s-building-segmentation/resolve/main/best.pt"
    )
    detector_model_path: str = "/app/storage/models/yolov8s-building-seg.pt"

    # Balanced / High Precision tier model (YOLOv8m)
    detector_medium_model_name: str = "yolov8m-building-seg"
    detector_medium_model_version: str = "keremberke-v1"
    detector_medium_model_url: str = (
        "https://huggingface.co/keremberke/yolov8m-building-segmentation/resolve/main/best.pt"
    )
    detector_medium_model_path: str = "/app/storage/models/yolov8m-building-seg.pt"

    # Optional custom fine-tuned model (.pt or .onnx) — overrides fast/balanced models when set
    detector_custom_model_path: str = ""
    detector_custom_model_name: str = "georoof-custom-seg"
    detector_custom_model_version: str = "custom-v1"

    # Optional MobileSAM contour refiner for high_precision profile
    detector_sam_model_path: str = "/app/storage/models/mobile_sam.pt"
    detector_sam_model_url: str = (
        "https://github.com/ultralytics/assets/releases/download/v8.3.0/mobile_sam.pt"
    )

    detector_tile_size: int = 1024
    detector_tile_overlap: int = 256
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
