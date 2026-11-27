import logging
import uuid
from datetime import timedelta
from pathlib import Path
from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready
from geoalchemy2.shape import from_shape
from sqlalchemy.orm import Session
from app.core.config import settings
from app.db.session import SessionLocal
from app.models.models import DetectionRun, ImageAsset, ProcessingJob, RoofPolygon, utc_now
from app.services.detection.factory import get_roof_detector
from app.services.detection.pipeline import run_tiled_roof_detection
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
    stale_job_ids: list[uuid.UUID] = []
    for job in stale_jobs:
        job.status = "failed"
        job.finished_at = now
        job.error_message = (
            "Processamento interrompido por queda ou timeout do worker. "
            "Você pode reprocessar a imagem."
        )
        stale_job_ids.append(job.id)
    if stale_job_ids:
        (
            db.query(DetectionRun)
            .filter(
                DetectionRun.job_id.in_(stale_job_ids),
                DetectionRun.status.in_(["queued", "running"]),
            )
            .update({DetectionRun.status: "failed"}, synchronize_session=False)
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


@celery_app.task(
    bind=True,
    name="georoof.roof_detection",
    soft_time_limit=settings.job_soft_timeout_seconds,
    time_limit=settings.job_hard_timeout_seconds,
    max_retries=settings.job_max_retries,
)
def run_roof_detection_job(self, job_id_str: str, run_id_str: str) -> dict:
    job_id = uuid.UUID(job_id_str)
    run_id = uuid.UUID(run_id_str)
    db = SessionLocal()
    try:
        job = db.get(ProcessingJob, job_id)
        run = db.get(DetectionRun, run_id)
        if not job or not run:
            if run and not job:
                run.status = "failed"
                db.commit()
            return {"status": "missing"}

        if job.status == "cancelled" or run.status == "cancelled":
            if run.status != "cancelled":
                run.status = "cancelled"
                db.commit()
            return {"status": "cancelled"}

        image = db.get(ImageAsset, run.image_id)
        if not image:
            now = utc_now()
            job.status = "failed"
            job.error_message = "Imagem associada ao job não foi encontrada."
            job.finished_at = now
            run.status = "failed"
            db.commit()
            return {"status": "failed"}

        source_path = Path(image.file_path)
        if not source_path.exists():
            now = utc_now()
            job.status = "failed"
            job.error_message = "Arquivo GeoTIFF não encontrado no armazenamento."
            job.finished_at = now
            run.status = "failed"
            db.commit()
            return {"status": "failed"}

        job.status = "running"
        job.started_at = utc_now()
        job.progress = 5
        job.error_message = None
        run.status = "running"
        db.commit()

        params = dict(run.params or job.params or {})
        analysis_profile = str(params.get("analysis_profile") or "balanced")
        confidence_threshold = float(
            params.get("confidence_threshold", settings.detector_default_confidence)
        )
        min_area_m2 = float(params.get("min_area_m2", settings.detector_default_min_area_m2))
        filter_vegetation = bool(params.get("filter_vegetation", True))
        regularize_polygons = bool(params.get("regularize_polygons", True))
        aoi_geojson = params.get("aoi_geojson")
        image_id_str = str(image.id)
        run_project_id = run.project_id
        run_image_id = run.image_id

        # Step 1: Load/warm up detector weights for the selected analysis profile
        detector = get_roof_detector(analysis_profile=analysis_profile)
        if _is_job_cancelled(db, job_id):
            run = db.get(DetectionRun, run_id)
            if run:
                run.status = "cancelled"
                db.commit()
            return {"status": "cancelled"}

        job = db.get(ProcessingJob, job_id)
        run = db.get(DetectionRun, run_id)
        if run:
            run.model_name = detector.model_name
            run.model_version = detector.model_version
        if job:
            job.progress = 12
        db.commit()

        last_progress = {"pct": 12}

        def _on_progress(pct: int) -> None:
            clamped = max(12, min(95, int(pct)))
            if clamped - last_progress["pct"] < 3:
                return
            last_progress["pct"] = clamped
            current_job = db.get(ProcessingJob, job_id)
            if current_job and current_job.status == "running":
                current_job.progress = clamped
                db.commit()

        def _check_cancelled() -> bool:
            return _is_job_cancelled(db, job_id)

        # Step 2: Execute tiled inference, vectorization, regularization, and cross-tile NMS
        detections, summary = run_tiled_roof_detection(
            image_id=image_id_str,
            raster_path=source_path,
            detector=detector,
            confidence_threshold=confidence_threshold,
            min_area_m2=min_area_m2,
            aoi_geojson=aoi_geojson,
            analysis_profile=analysis_profile,
            filter_vegetation=filter_vegetation,
            regularize_polygons=regularize_polygons,
            progress_callback=_on_progress,
            cancel_check=_check_cancelled,
        )

        if summary.get("cancelled") or _is_job_cancelled(db, job_id):
            run = db.get(DetectionRun, run_id)
            if run:
                run.status = "cancelled"
                db.commit()
            return {"status": "cancelled"}

        # Step 3: Persist detected polygons idempotently
        db.query(RoofPolygon).filter(RoofPolygon.run_id == run_id).delete(synchronize_session=False)
        rows = [
            RoofPolygon(
                run_id=run_id,
                project_id=run_project_id,
                image_id=run_image_id,
                geometry=from_shape(item["geometry"], srid=4326),
                confidence=item["confidence"],
                area_m2=item["area_m2"],
                perimeter_m=item["perimeter_m"],
                source="ai",
                review_status="unreviewed",
                properties=item.get("properties") or {},
            )
            for item in detections
        ]
        if rows:
            db.bulk_save_objects(rows)

        run = db.get(DetectionRun, run_id)
        job = db.get(ProcessingJob, job_id)
        if run:
            run.status = "completed"
            run.total_roofs = len(rows)
        if job:
            job.status = "completed"
            job.progress = 100
            job.finished_at = utc_now()
            job.result_summary = summary
        db.commit()

        return {
            "status": "completed",
            "job_id": job_id_str,
            "run_id": run_id_str,
            "total_roofs": len(rows),
        }

    except SoftTimeLimitExceeded:
        db.rollback()
        job = db.get(ProcessingJob, job_id)
        run = db.get(DetectionRun, run_id)
        if job and job.status != "cancelled":
            job.status = "failed"
            job.error_message = (
                f"Tempo limite excedido ({settings.job_soft_timeout_seconds}s) durante a detecção de telhados."
            )
            job.finished_at = utc_now()
        if run and run.status != "cancelled":
            run.status = "failed"
        db.commit()
        raise
    except Exception as exc:
        db.rollback()
        if self.request.retries < self.max_retries:
            countdown = 5 * (self.request.retries + 1)
            job = db.get(ProcessingJob, job_id)
            run = db.get(DetectionRun, run_id)
            if job and job.status != "cancelled":
                job.status = "queued"
                job.error_message = f"Tentativa {self.request.retries + 1} falhou ({exc}). Reagendando..."
                if run and run.status != "cancelled":
                    run.status = "queued"
                db.commit()
            raise self.retry(exc=exc, countdown=countdown)

        job = db.get(ProcessingJob, job_id)
        run = db.get(DetectionRun, run_id)
        if job and job.status != "cancelled":
            job.status = "failed"
            job.error_message = str(exc)
            job.finished_at = utc_now()
        if run and run.status != "cancelled":
            run.status = "failed"
        db.commit()
        raise
    finally:
        db.close()
