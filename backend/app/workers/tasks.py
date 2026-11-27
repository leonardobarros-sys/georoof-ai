import logging
import uuid
from datetime import timedelta
from pathlib import Path
from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready
from sqlalchemy.orm import Session
from app.core.config import settings
from app.db.session import SessionLocal
from app.models.models import ImageAsset, ProcessingJob, utc_now
from app.services.tile_service import (
    compute_tile_metadata,
    ensure_collar_mask,
    ensure_visual_raster,
    get_or_create_preview_png,
)
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def recover_orphaned_jobs(db: Session, mark_all_running: bool = False) -> int:
    """
    Mark stale 'running' jobs as 'failed' if a worker crashed or exceeded the orphan timeout.
    When called on worker_ready with mark_all_running=True, any leftover 'running' jobs from a
    crashed worker are immediately reconciled.
    """
    now = utc_now()
    query = db.query(ProcessingJob).filter(ProcessingJob.status == "running")
    if not mark_all_running:
        cutoff = now - timedelta(seconds=settings.job_orphan_timeout_seconds)
        query = query.filter(ProcessingJob.started_at.isnot(None), ProcessingJob.started_at < cutoff)

    stale_jobs = query.all()
    for job in stale_jobs:
        job.status = "failed"
        job.finished_at = now
        job.error_message = (
            "Processamento interrompido por queda ou timeout do worker. "
            "Você pode reprocessar a imagem."
        )
    if stale_jobs:
        db.commit()
    return len(stale_jobs)


@worker_ready.connect
def on_worker_ready(**_kwargs) -> None:
    db = SessionLocal()
    try:
        recovered = recover_orphaned_jobs(db, mark_all_running=True)
        if recovered:
            logger.warning("Marked %s orphaned running job(s) as failed on worker startup.", recovered)
    except Exception as exc:
        logger.exception("Failed to reconcile orphaned jobs on worker startup: %s", exc)
    finally:
        db.close()


def _is_job_cancelled(db: Session, job_id: uuid.UUID) -> bool:
    db.expire_all()
    job = db.get(ProcessingJob, job_id)
    return job is None or job.status == "cancelled"


@celery_app.task(
    bind=True,
    name="georoof.cog_generation",
    soft_time_limit=settings.job_soft_timeout_seconds,
    time_limit=settings.job_hard_timeout_seconds,
    max_retries=settings.job_max_retries,
)
def run_cog_generation_job(self, job_id_str: str) -> dict:
    job_id = uuid.UUID(job_id_str)
    db = SessionLocal()
    try:
        job = db.get(ProcessingJob, job_id)
        if not job:
            return {"status": "missing"}
        if job.status == "cancelled":
            return {"status": "cancelled"}

        image = db.get(ImageAsset, job.image_id) if job.image_id else None
        if not image:
            job.status = "failed"
            job.error_message = "Imagem associada ao job não foi encontrada."
            job.finished_at = utc_now()
            db.commit()
            return {"status": "failed"}

        source_path = Path(image.file_path)
        if not source_path.exists():
            job.status = "failed"
            job.error_message = "Arquivo GeoTIFF não encontrado no armazenamento."
            job.finished_at = utc_now()
            db.commit()
            return {"status": "failed"}

        job.status = "running"
        job.started_at = utc_now()
        job.progress = 15
        job.error_message = None
        db.commit()

        # Step 1: Prepare visual COG with overviews
        visual_path = ensure_visual_raster(str(image.id), source_path)
        if _is_job_cancelled(db, job_id):
            return {"status": "cancelled"}
        job = db.get(ProcessingJob, job_id)
        if job:
            job.progress = 55
            db.commit()

        # Step 2: Detect/generate smart exterior collar trimap mask
        mask_path, collar_color = ensure_collar_mask(str(image.id), visual_path)
        if _is_job_cancelled(db, job_id):
            return {"status": "cancelled"}
        job = db.get(ProcessingJob, job_id)
        if job:
            job.progress = 75
            db.commit()

        # Step 3: Warm up preview PNG & TileJSON metadata
        get_or_create_preview_png(str(image.id), source_path, max_size=512, trim_collar=True)
        tile_meta = compute_tile_metadata(str(image.id), source_path)

        if _is_job_cancelled(db, job_id):
            return {"status": "cancelled"}

        job = db.get(ProcessingJob, job_id)
        if job:
            job.status = "completed"
            job.progress = 100
            job.finished_at = utc_now()
            job.result_summary = {
                "visual_cog_derived": visual_path != source_path,
                "collar_detected": collar_color,
                "collar_mask_ready": mask_path is not None,
                "minzoom": tile_meta["minzoom"],
                "maxzoom": tile_meta["maxzoom"],
                "preview_ready": True,
            }
            db.commit()

        return {"status": "completed", "job_id": job_id_str}

    except SoftTimeLimitExceeded:
        db.rollback()
        job = db.get(ProcessingJob, job_id)
        if job and job.status != "cancelled":
            job.status = "failed"
            job.error_message = (
                f"Tempo limite excedido ({settings.job_soft_timeout_seconds}s) durante o processamento do raster."
            )
            job.finished_at = utc_now()
            db.commit()
        raise
    except Exception as exc:
        db.rollback()
        if self.request.retries < self.max_retries:
            countdown = 5 * (self.request.retries + 1)
            job = db.get(ProcessingJob, job_id)
            if job and job.status != "cancelled":
                job.status = "queued"
                job.error_message = f"Tentativa {self.request.retries + 1} falhou ({exc}). Reagendando..."
                db.commit()
            raise self.retry(exc=exc, countdown=countdown)

        job = db.get(ProcessingJob, job_id)
        if job and job.status != "cancelled":
            job.status = "failed"
            job.error_message = str(exc)
            job.finished_at = utc_now()
            db.commit()
        raise
    finally:
        db.close()
