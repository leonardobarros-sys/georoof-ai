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

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
Path(settings.storage_dir).mkdir(parents=True, exist_ok=True)
