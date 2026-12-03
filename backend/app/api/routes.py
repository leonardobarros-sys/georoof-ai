import shutil
import uuid
from pathlib import Path
from datetime import datetime, date, timezone
from typing import Literal
import redis
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, UploadFile, File, Form
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload
from geoalchemy2.shape import from_shape, to_shape
from app.db.session import get_db
from app.models.models import (
    AreaOfInterest,
    Project,
    ImageAsset,
    ProcessingJob,
    DetectionRun,
    RoofPolygon,
    utc_now,
)
from app.schemas.schemas import (
    ProjectCreate,
    ProjectUpdate,
    ProjectOut,
    ImageUpdate,
    ImageOut,
    TileJSONOut,
    ProcessingJobOut,
    DetectionRunCreate,
    DetectionRunOut,
    DetectionTriggerOut,
    RoofPolygonCreate,
    RoofPolygonUpdate,
    RoofFeatureOut,
    RoofFeatureCollectionOut,
    AoiCreate,
    AoiOut,
    DetectionSummaryOut,
    ProjectAnalyticsOut,
)
from app.services.analytics_service import (
    VALID_AOI_CATEGORIES,
    compute_detection_summary,
    compute_metric_area_and_perimeter,
    compute_project_analytics,
    normalize_multipolygon_4326,
    parse_aoi_upload,
)
from app.services.export_service import (
    build_csv_export,
    build_geojson_export,
    build_gpkg_export,
    build_pdf_report,
    build_shapefile_zip_export,
)
from app.services.raster_service import inspect_geotiff, RasterValidationError
from app.services.tile_service import (
    build_tilejson,
    get_or_create_preview_png,
    make_etag,
    render_xyz_tile,
)
from app.services.detection.pipeline import (
    ResolutionEligibilityError,
    compute_geodesic_metrics,
    normalize_polygon_4326,
    validate_image_resolution,
)
from app.services.detection.profiles import resolve_analysis_profile
from app.workers.celery_app import celery_app
from app.workers.tasks import recover_orphaned_jobs, run_cog_generation_job, run_roof_detection_job
from app.core.config import settings

router = APIRouter(prefix="/api")

TILE_CACHE_CONTROL = "public, max-age=86400"


def parse_acquisition_date(value: datetime | date | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    raw = value.strip()
    if not raw:
        return None
    try:
        if len(raw) == 10:
            parsed_date = date.fromisoformat(raw)
            return datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=timezone.utc)
        normalized = raw.replace("Z", "+00:00")
        parsed_dt = datetime.fromisoformat(normalized)
        return parsed_dt if parsed_dt.tzinfo else parsed_dt.replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="Data de aquisição inválida. Use o formato YYYY-MM-DD ou ISO-8601.",
        ) from exc


def remove_image_files(item: ImageAsset) -> None:
    try:
        if item.file_path:
            Path(item.file_path).unlink(missing_ok=True)
    except OSError:
        pass
    derived_dir = Path(settings.storage_dir) / "derived" / str(item.id)
    if derived_dir.exists():
        shutil.rmtree(derived_dir, ignore_errors=True)


def effective_resolution_meters(item: ImageAsset) -> float | None:
    if item.resolution_meters_approx is not None:
        return item.resolution_meters_approx
    if item.resolution_x is not None and (item.resolution_unit or "").strip().lower() in {
        "metros",
        "metre",
        "meter",
        "m",
    }:
        rx = abs(float(item.resolution_x))
        ry = abs(float(item.resolution_y)) if item.resolution_y is not None else rx
        return (rx + ry) / 2.0
    return None


def serialize_image(item: ImageAsset) -> dict:
    footprint = to_shape(item.footprint).__geo_interface__ if item.footprint is not None else None
    return {
        "id": item.id,
        "project_id": item.project_id,
        "original_filename": item.original_filename,
        "file_size_bytes": item.file_size_bytes,
        "width": item.width,
        "height": item.height,
        "band_count": item.band_count,
        "crs": item.crs,
        "bounds_native": item.bounds_native,
        "resolution_x": item.resolution_x,
        "resolution_y": item.resolution_y,
        "resolution_unit": item.resolution_unit,
        "dtype": item.dtype,
        "nodata_value": item.nodata_value,
        "is_cog": bool(item.is_cog),
        "resolution_meters_approx": effective_resolution_meters(item),
        "acquisition_date": item.acquisition_date,
        "created_at": item.created_at,
        "footprint_geojson": footprint,
    }


def serialize_job(job: ProcessingJob) -> dict:
    image_filename = None
    if job.image is not None:
        image_filename = job.image.original_filename
    elif isinstance(job.params, dict):
        image_filename = job.params.get("original_filename")

    return {
        "id": job.id,
        "project_id": job.project_id,
        "image_id": job.image_id,
        "image_filename": image_filename,
        "job_type": job.job_type,
        "status": job.status,
        "progress": job.progress,
        "params": job.params or {},
        "result_summary": job.result_summary,
        "error_message": job.error_message,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
    }


def serialize_detection_run(db: Session, run: DetectionRun) -> dict:
    rows = (
        db.query(
            RoofPolygon.review_status,
            RoofPolygon.source,
            func.count(RoofPolygon.id),
            func.coalesce(func.sum(RoofPolygon.area_m2), 0.0),
        )
        .filter(RoofPolygon.run_id == run.id)
        .group_by(RoofPolygon.review_status, RoofPolygon.source)
        .all()
    )
    total_count = 0
    approved_count = 0
    rejected_count = 0
    edited_count = 0
    manual_count = 0
    total_area_m2 = 0.0

    for review_status, source, count_val, area_sum in rows:
        cnt = int(count_val or 0)
        area = float(area_sum or 0.0)
        total_count += cnt
        if review_status == "approved":
            approved_count += cnt
        elif review_status == "rejected":
            rejected_count += cnt
        elif review_status == "edited":
            edited_count += cnt
        if source == "manual":
            manual_count += cnt
        if review_status != "rejected":
            total_area_m2 += area

    effective_total = total_count if total_count > 0 or run.status == "completed" else run.total_roofs
    return {
        "id": run.id,
        "project_id": run.project_id,
        "image_id": run.image_id,
        "job_id": run.job_id,
        "model_name": run.model_name,
        "model_version": run.model_version,
        "params": run.params or {},
        "status": run.status,
        "total_roofs": effective_total,
        "approved_count": approved_count,
        "rejected_count": rejected_count,
        "edited_count": edited_count,
        "manual_count": manual_count,
        "total_area_m2": round(total_area_m2, 2),
        "created_at": run.created_at,
    }


def serialize_roof_feature(roof: RoofPolygon) -> dict:
    geom_dict = to_shape(roof.geometry).__geo_interface__
    return {
        "type": "Feature",
        "id": roof.id,
        "geometry": geom_dict,
        "properties": {
            "id": roof.id,
            "run_id": roof.run_id,
            "project_id": roof.project_id,
            "image_id": roof.image_id,
            "confidence": roof.confidence,
            "area_m2": round(float(roof.area_m2), 2),
            "perimeter_m": round(float(roof.perimeter_m), 2),
            "source": roof.source,
            "review_status": roof.review_status,
            "extra": roof.properties or {},
            "created_at": roof.created_at,
            "updated_at": roof.updated_at,
        },
    }


def serialize_aoi(aoi: AreaOfInterest) -> dict:
    geom = to_shape(aoi.geometry)
    if geom.geom_type == "MultiPolygon" and len(geom.geoms) == 1:
        geom_geojson = geom.geoms[0].__geo_interface__
    else:
        geom_geojson = geom.__geo_interface__
    return {
        "id": aoi.id,
        "project_id": aoi.project_id,
        "name": aoi.name,
        "description": aoi.description,
        "category": aoi.category,
        "area_m2": round(float(aoi.area_m2), 2),
        "area_ha": round(float(aoi.area_m2) / 10000.0, 4),
        "perimeter_m": round(float(aoi.perimeter_m), 2),
        "source": aoi.source,
        "properties": aoi.properties or {},
        "geometry_geojson": geom_geojson,
        "created_at": aoi.created_at,
        "updated_at": aoi.updated_at,
    }


def _compute_postgis_metrics(db: Session, polygon_4326, image_crs: str | None = None) -> tuple[float, float]:
    """Calculate exact metric area_m2 and perimeter_m in PostGIS (image UTM SRID or WGS84 geography)."""
    return compute_metric_area_and_perimeter(db, polygon_4326, image_crs=image_crs)


def enqueue_cog_generation(db: Session, item: ImageAsset) -> ProcessingJob:
    job = ProcessingJob(
        project_id=item.project_id,
        image_id=item.id,
        job_type="cog_generation",
        status="queued",
        progress=0,
        params={"original_filename": item.original_filename},
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        async_result = run_cog_generation_job.delay(str(job.id))
        job.celery_task_id = async_result.id
        db.commit()
        db.refresh(job)
    except Exception as exc:
        job.status = "failed"
        job.error_message = f"Não foi possível enfileirar o job no worker: {exc}"
        job.finished_at = utc_now()
        db.commit()
        db.refresh(job)
    return job


def _get_existing_image_and_path(image_id: uuid.UUID, db: Session) -> tuple[ImageAsset, Path]:
    item = db.get(ImageAsset, image_id)
    if not item:
        raise HTTPException(404, "Imagem não encontrada.")
    path = Path(item.file_path)
    if not path.exists():
        raise HTTPException(404, "Arquivo raster não encontrado no armazenamento.")
    return item, path


@router.get("/health")
def health(db: Session = Depends(get_db)):
    from sqlalchemy import text
    db.execute(text("SELECT 1"))
    redis_status = "connected"
    try:
        client = redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1)
        client.ping()
    except Exception:
        redis_status = "unavailable"
    return {
        "status": "ok",
        "service": "georoof-api",
        "database": "connected",
        "redis": redis_status,
    }


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db)):
    return db.query(Project).order_by(Project.created_at.desc()).all()


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    if not payload.name.strip():
        raise HTTPException(400, "O nome do projeto é obrigatório.")
    project = Project(
        name=payload.name.strip(),
        description=payload.description,
        municipality=payload.municipality,
        state=payload.state.upper() if payload.state else None,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: uuid.UUID, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Projeto não encontrado.")
    return project


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def update_project(project_id: uuid.UUID, payload: ProjectUpdate, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Projeto não encontrado.")

    fields = payload.model_fields_set
    if "name" in fields:
        if not payload.name or not payload.name.strip():
            raise HTTPException(400, "O nome do projeto não pode ficar vazio.")
        project.name = payload.name.strip()
    if "description" in fields:
        project.description = payload.description
    if "municipality" in fields:
        project.municipality = payload.municipality
    if "state" in fields:
        project.state = payload.state.strip().upper() if payload.state else None

    db.commit()
    db.refresh(project)
    return project


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: uuid.UUID, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Projeto não encontrado.")

    associated_images = list(project.images)
    for image in associated_images:
        remove_image_files(image)

    db.delete(project)
    db.commit()
    return None


@router.get("/images", response_model=list[ImageOut])
def list_images(project_id: uuid.UUID | None = None, db: Session = Depends(get_db)):
    query = db.query(ImageAsset)
    if project_id:
        query = query.filter(ImageAsset.project_id == project_id)
    items = query.order_by(ImageAsset.created_at.desc()).all()
    return [serialize_image(item) for item in items]


@router.post("/images/upload", response_model=ImageOut, status_code=201)
async def upload_image(
    project_id: uuid.UUID = Form(...),
    acquisition_date: str | None = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Projeto não encontrado.")

    parsed_acquisition_date = parse_acquisition_date(acquisition_date)

    filename = Path(file.filename or "imagem.tif").name
    if Path(filename).suffix.lower() not in {".tif", ".tiff"}:
        raise HTTPException(415, "Envie um arquivo GeoTIFF com extensão .tif ou .tiff.")

    max_bytes = settings.max_upload_mb * 1024 * 1024
    stored_name = f"{uuid.uuid4()}{Path(filename).suffix.lower()}"
    target = Path(settings.storage_dir) / stored_name
    total = 0

    try:
        with target.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(413, f"Arquivo excede o limite de {settings.max_upload_mb} MB.")
                destination.write(chunk)

        if total == 0:
            raise HTTPException(400, "O arquivo enviado está vazio.")

        metadata = inspect_geotiff(target)
        item = ImageAsset(
            project_id=project_id,
            original_filename=filename,
            stored_filename=stored_name,
            file_path=str(target),
            file_size_bytes=total,
            width=metadata["width"],
            height=metadata["height"],
            band_count=metadata["band_count"],
            crs=metadata["crs"],
            bounds_native=metadata["bounds_native"],
            resolution_x=metadata["resolution_x"],
            resolution_y=metadata["resolution_y"],
            resolution_unit=metadata["resolution_unit"],
            dtype=metadata["dtype"],
            nodata_value=metadata["nodata_value"],
            is_cog=metadata["is_cog"],
            resolution_meters_approx=metadata["resolution_meters_approx"],
            acquisition_date=parsed_acquisition_date,
            footprint=metadata["footprint"],
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        # Dispara a preparação de COG/overviews/máscara/preview em segundo plano no worker
        enqueue_cog_generation(db, item)

        return serialize_image(item)
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    except RasterValidationError as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(422, str(exc))
    except Exception as exc:
        db.rollback()
        target.unlink(missing_ok=True)
        raise HTTPException(500, f"Falha ao registrar imagem: {exc}")
    finally:
        await file.close()


@router.post("/images/{image_id}/prepare-cog", response_model=ProcessingJobOut, status_code=202)
def trigger_prepare_cog(image_id: uuid.UUID, db: Session = Depends(get_db)):
    item, _ = _get_existing_image_and_path(image_id, db)
    job = enqueue_cog_generation(db, item)
    return serialize_job(job)


@router.get("/images/{image_id}", response_model=ImageOut)
def get_image(image_id: uuid.UUID, db: Session = Depends(get_db)):
    item = db.get(ImageAsset, image_id)
    if not item:
        raise HTTPException(404, "Imagem não encontrada.")
    return serialize_image(item)


@router.patch("/images/{image_id}", response_model=ImageOut)
def update_image(image_id: uuid.UUID, payload: ImageUpdate, db: Session = Depends(get_db)):
    item = db.get(ImageAsset, image_id)
    if not item:
        raise HTTPException(404, "Imagem não encontrada.")

    fields = payload.model_fields_set
    if "original_filename" in fields:
        if not payload.original_filename or not payload.original_filename.strip():
            raise HTTPException(400, "O nome do arquivo não pode ficar vazio.")
        item.original_filename = payload.original_filename.strip()
    if "acquisition_date" in fields:
        item.acquisition_date = parse_acquisition_date(payload.acquisition_date)

    db.commit()
    db.refresh(item)
    return serialize_image(item)


@router.delete("/images/{image_id}", status_code=204)
def delete_image(image_id: uuid.UUID, db: Session = Depends(get_db)):
    item = db.get(ImageAsset, image_id)
    if not item:
        raise HTTPException(404, "Imagem não encontrada.")

    remove_image_files(item)
    db.delete(item)
    db.commit()
    return None


@router.get("/images/{image_id}/download")
def download_image(image_id: uuid.UUID, db: Session = Depends(get_db)):
    item, path = _get_existing_image_and_path(image_id, db)
    return FileResponse(path, filename=item.original_filename, media_type="image/tiff")


@router.get("/images/{image_id}/preview.png")
def get_image_preview(
    image_id: uuid.UUID,
    request: Request,
    trim_collar: bool = True,
    db: Session = Depends(get_db),
):
    item, path = _get_existing_image_and_path(image_id, db)
    etag = make_etag(str(item.id), path, f"preview-512-{int(trim_collar)}")
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": TILE_CACHE_CONTROL})

    png_bytes = get_or_create_preview_png(str(item.id), path, max_size=512, trim_collar=trim_collar)
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"ETag": etag, "Cache-Control": TILE_CACHE_CONTROL},
    )


@router.get("/images/{image_id}/tilejson.json", response_model=TileJSONOut)
def get_image_tilejson(image_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    item, path = _get_existing_image_and_path(image_id, db)
    base_url = str(request.base_url).rstrip("/")
    return build_tilejson(str(item.id), path, base_url=base_url, name=item.original_filename)


@router.get("/images/{image_id}/tiles/{z}/{x}/{y}.png")
def get_image_tile(
    image_id: uuid.UUID,
    z: int,
    x: int,
    y: int,
    request: Request,
    trim_collar: bool = True,
    db: Session = Depends(get_db),
):
    item, path = _get_existing_image_and_path(image_id, db)
    etag = make_etag(str(item.id), path, f"tile-{z}-{x}-{y}-{int(trim_collar)}")
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": TILE_CACHE_CONTROL})

    tile_bytes = render_xyz_tile(str(item.id), path, z=z, x=x, y=y, trim_collar=trim_collar)
    if tile_bytes is None:
        return Response(
            status_code=204,
            headers={"ETag": etag, "Cache-Control": TILE_CACHE_CONTROL},
        )

    return Response(
        content=tile_bytes,
        media_type="image/png",
        headers={"ETag": etag, "Cache-Control": TILE_CACHE_CONTROL},
    )


# ---------------------------------------------------------------------------
# Stage D4 — Roof Detection & Vector Editing Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/images/{image_id}/detect-roofs",
    response_model=DetectionTriggerOut,
    status_code=202,
)
def trigger_roof_detection(
    image_id: uuid.UUID,
    payload: DetectionRunCreate | None = None,
    db: Session = Depends(get_db),
):
    item, _ = _get_existing_image_and_path(image_id, db)
    params_in = payload or DetectionRunCreate()

    try:
        warning = validate_image_resolution(
            effective_resolution_meters(item),
            force_low_resolution=params_in.force_low_resolution,
        )
    except ResolutionEligibilityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if params_in.aoi_geojson is not None:
        try:
            normalize_polygon_4326(params_in.aoi_geojson)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"AOI GeoJSON inválido: {exc}") from exc

    profile = resolve_analysis_profile(params_in.analysis_profile)
    effective_confidence = (
        float(params_in.confidence_threshold)
        if params_in.confidence_threshold is not None
        else profile.default_confidence
    )

    semantic_path = (settings.detector_semantic_model_path or "").strip()
    custom_path = (settings.detector_custom_model_path or "").strip()
    engine_pref = (settings.detector_engine or "auto").strip().lower()
    if engine_pref in {"auto", "semantic", "semantic_onnx", "unet", "unetpp"} and semantic_path and Path(semantic_path).exists():
        initial_model_name = settings.detector_semantic_model_name
        initial_model_version = settings.detector_semantic_model_version
    elif custom_path and Path(custom_path).exists():
        initial_model_name = settings.detector_custom_model_name
        initial_model_version = settings.detector_custom_model_version
    elif profile.model_tier == "balanced":
        initial_model_name = settings.detector_medium_model_name
        initial_model_version = settings.detector_medium_model_version
    else:
        initial_model_name = settings.detector_model_name
        initial_model_version = settings.detector_model_version

    run_params = {
        "original_filename": item.original_filename,
        "analysis_profile": profile.name,
        "analysis_profile_label": profile.label,
        "confidence_threshold": effective_confidence,
        "min_area_m2": params_in.min_area_m2,
        "filter_vegetation": params_in.filter_vegetation,
        "regularize_polygons": params_in.regularize_polygons,
        "aoi_geojson": params_in.aoi_geojson,
        "force_low_resolution": params_in.force_low_resolution,
        "resolution_warning": warning,
    }

    job = ProcessingJob(
        project_id=item.project_id,
        image_id=item.id,
        job_type="roof_detection",
        status="queued",
        progress=0,
        params=run_params,
    )
    db.add(job)
    db.flush()

    run = DetectionRun(
        project_id=item.project_id,
        image_id=item.id,
        job_id=job.id,
        model_name=initial_model_name,
        model_version=initial_model_version,
        params=run_params,
        status="queued",
        total_roofs=0,
    )
    db.add(run)
    db.commit()
    db.refresh(job)
    db.refresh(run)

    try:
        async_result = run_roof_detection_job.delay(str(job.id), str(run.id))
        job.celery_task_id = async_result.id
        db.commit()
        db.refresh(job)
    except Exception as exc:
        job.status = "failed"
        job.error_message = f"Não foi possível enfileirar a detecção no worker: {exc}"
        job.finished_at = utc_now()
        run.status = "failed"
        db.commit()
        db.refresh(job)
        db.refresh(run)

    return {
        "run": serialize_detection_run(db, run),
        "job": serialize_job(job),
        "warning": warning,
    }


@router.get("/images/{image_id}/detections", response_model=list[DetectionRunOut])
def list_image_detections(image_id: uuid.UUID, db: Session = Depends(get_db)):
    item = db.get(ImageAsset, image_id)
    if not item:
        raise HTTPException(404, "Imagem não encontrada.")
    recover_orphaned_jobs(db, mark_all_running=False)
    runs = (
        db.query(DetectionRun)
        .filter(DetectionRun.image_id == image_id)
        .order_by(DetectionRun.created_at.desc())
        .all()
    )
    return [serialize_detection_run(db, run) for run in runs]


@router.get("/detections/{run_id}/roofs", response_model=RoofFeatureCollectionOut)
def list_detection_roofs(
    run_id: uuid.UUID,
    bbox: str | None = Query(default=None, description="minx,miny,maxx,maxy in EPSG:4326"),
    aoi_id: uuid.UUID | None = Query(default=None, description="Filtrar telhados que intersectam a AOI"),
    min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
    review_status: str | None = Query(default=None),
    include_rejected: bool = Query(default=True),
    db: Session = Depends(get_db),
):
    run = db.get(DetectionRun, run_id)
    if not run:
        raise HTTPException(404, "Execução de detecção não encontrada.")

    query = db.query(RoofPolygon).filter(RoofPolygon.run_id == run_id)

    if aoi_id is not None:
        aoi = db.get(AreaOfInterest, aoi_id)
        if not aoi:
            raise HTTPException(404, "Área de interesse (AOI) não encontrada.")
        query = query.join(AreaOfInterest, AreaOfInterest.id == aoi_id).filter(
            func.ST_Intersects(RoofPolygon.geometry, AreaOfInterest.geometry)
        )

    if bbox:
        parts = [p.strip() for p in bbox.split(",")]
        if len(parts) != 4:
            raise HTTPException(422, "Parâmetro bbox inválido. Use minx,miny,maxx,maxy.")
        try:
            minx, miny, maxx, maxy = (float(p) for p in parts)
        except ValueError as exc:
            raise HTTPException(422, "Parâmetro bbox deve conter 4 números.") from exc
        if minx >= maxx or miny >= maxy:
            raise HTTPException(422, "Parâmetro bbox deve satisfazer minx < maxx e miny < maxy.")
        envelope = func.ST_MakeEnvelope(minx, miny, maxx, maxy, 4326)
        query = query.filter(func.ST_Intersects(RoofPolygon.geometry, envelope))

    if min_confidence is not None:
        query = query.filter(
            (RoofPolygon.source == "manual") | (RoofPolygon.confidence >= min_confidence)
        )

    if review_status:
        query = query.filter(RoofPolygon.review_status == review_status)
    elif not include_rejected:
        query = query.filter(RoofPolygon.review_status != "rejected")

    roofs = query.order_by(RoofPolygon.area_m2.desc()).all()
    features = [serialize_roof_feature(roof) for roof in roofs]
    return {
        "type": "FeatureCollection",
        "run_id": run.id,
        "total_count": len(features),
        "features": features,
    }


@router.post("/detections/{run_id}/roofs", response_model=RoofFeatureOut, status_code=201)
def create_manual_roof(
    run_id: uuid.UUID,
    payload: RoofPolygonCreate,
    db: Session = Depends(get_db),
):
    run = db.get(DetectionRun, run_id)
    if not run:
        raise HTTPException(404, "Execução de detecção não encontrada.")

    try:
        polygon = normalize_polygon_4326(payload.geometry)
    except ValueError as exc:
        raise HTTPException(422, f"Geometria do polígono inválida: {exc}") from exc

    image = db.get(ImageAsset, run.image_id)
    area_m2, perimeter_m = _compute_postgis_metrics(db, polygon, image_crs=image.crs if image else None)
    if area_m2 <= 0.1:
        raise HTTPException(422, "Polígono muito pequeno ou degenerado.")

    roof = RoofPolygon(
        run_id=run.id,
        project_id=run.project_id,
        image_id=run.image_id,
        geometry=from_shape(polygon, srid=4326),
        confidence=1.0,
        area_m2=area_m2,
        perimeter_m=perimeter_m,
        source="manual",
        review_status=payload.review_status,
        properties=payload.properties or {},
    )
    db.add(roof)
    db.flush()

    run.total_roofs = (
        db.query(func.count(RoofPolygon.id)).filter(RoofPolygon.run_id == run.id).scalar() or 0
    )
    db.commit()
    db.refresh(roof)
    return serialize_roof_feature(roof)


@router.patch("/roofs/{roof_id}", response_model=RoofFeatureOut)
def update_roof_polygon(
    roof_id: uuid.UUID,
    payload: RoofPolygonUpdate,
    db: Session = Depends(get_db),
):
    roof = db.get(RoofPolygon, roof_id)
    if not roof:
        raise HTTPException(404, "Polígono de telhado não encontrado.")

    fields = payload.model_fields_set
    if "geometry" in fields and payload.geometry is not None:
        try:
            polygon = normalize_polygon_4326(payload.geometry)
        except ValueError as exc:
            raise HTTPException(422, f"Geometria do polígono inválida: {exc}") from exc
        image = db.get(ImageAsset, roof.image_id)
        area_m2, perimeter_m = _compute_postgis_metrics(db, polygon, image_crs=image.crs if image else None)
        if area_m2 <= 0.1:
            raise HTTPException(422, "Polígono editado muito pequeno ou degenerado.")
        roof.geometry = from_shape(polygon, srid=4326)
        roof.area_m2 = area_m2
        roof.perimeter_m = perimeter_m
        if "review_status" not in fields:
            roof.review_status = "edited"

    if "review_status" in fields and payload.review_status is not None:
        roof.review_status = payload.review_status

    if "properties" in fields and payload.properties is not None:
        merged = dict(roof.properties or {})
        merged.update(payload.properties)
        roof.properties = merged

    roof.updated_at = utc_now()
    db.commit()
    db.refresh(roof)
    return serialize_roof_feature(roof)


@router.delete("/roofs/{roof_id}", status_code=204)
def delete_roof_polygon(roof_id: uuid.UUID, db: Session = Depends(get_db)):
    roof = db.get(RoofPolygon, roof_id)
    if not roof:
        raise HTTPException(404, "Polígono de telhado não encontrado.")

    run_id = roof.run_id
    db.delete(roof)
    db.flush()

    run = db.get(DetectionRun, run_id)
    if run:
        run.total_roofs = (
            db.query(func.count(RoofPolygon.id)).filter(RoofPolygon.run_id == run_id).scalar() or 0
        )
    db.commit()
    return None


# ---------------------------------------------------------------------------
# Stage D3 — Processing Jobs Endpoints
# ---------------------------------------------------------------------------


@router.get("/jobs", response_model=list[ProcessingJobOut])
def list_jobs(
    project_id: uuid.UUID | None = None,
    image_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    recover_orphaned_jobs(db, mark_all_running=False)
    query = db.query(ProcessingJob).options(joinedload(ProcessingJob.image))
    if project_id:
        query = query.filter(ProcessingJob.project_id == project_id)
    if image_id:
        query = query.filter(ProcessingJob.image_id == image_id)
    if status:
        query = query.filter(ProcessingJob.status == status)
    jobs = query.order_by(ProcessingJob.created_at.desc()).limit(limit).all()
    return [serialize_job(job) for job in jobs]


@router.get("/jobs/{job_id}", response_model=ProcessingJobOut)
def get_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    recover_orphaned_jobs(db, mark_all_running=False)
    job = (
        db.query(ProcessingJob)
        .options(joinedload(ProcessingJob.image))
        .filter(ProcessingJob.id == job_id)
        .first()
    )
    if not job:
        raise HTTPException(404, "Job não encontrado.")
    return serialize_job(job)


@router.post("/jobs/{job_id}/cancel", response_model=ProcessingJobOut)
def cancel_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    job = (
        db.query(ProcessingJob)
        .options(joinedload(ProcessingJob.image))
        .filter(ProcessingJob.id == job_id)
        .first()
    )
    if not job:
        raise HTTPException(404, "Job não encontrado.")
    if job.status not in {"queued", "running"}:
        raise HTTPException(409, f"Job não pode ser cancelado no status '{job.status}'.")

    job.status = "cancelled"
    job.finished_at = utc_now()
    job.error_message = "Cancelado pelo usuário."

    related_run = db.query(DetectionRun).filter(DetectionRun.job_id == job.id).first()
    if related_run and related_run.status in {"queued", "running"}:
        related_run.status = "cancelled"

    db.commit()
    db.refresh(job)

    if job.celery_task_id:
        try:
            celery_app.control.revoke(job.celery_task_id, terminate=True)
        except Exception:
            pass

    return serialize_job(job)


# ---------------------------------------------------------------------------
# Stage D5 — Areas of Interest (AOIs), Built-Up Area Analytics & Exports
# ---------------------------------------------------------------------------


def _persist_aoi(
    db: Session,
    project: Project,
    name: str,
    description: str | None,
    category: str,
    multipolygon,
    source: str,
    properties: dict,
) -> AreaOfInterest:
    cleaned_name = (name or "").strip()
    if not cleaned_name:
        raise HTTPException(422, "O nome da área de interesse (AOI) é obrigatório.")

    cleaned_category = (category or "custom").strip().lower()
    if cleaned_category not in VALID_AOI_CATEGORIES:
        cleaned_category = "custom"

    # Prefer projected metric CRS from a project image if available, else WGS84 geography
    sample_image = (
        db.query(ImageAsset)
        .filter(ImageAsset.project_id == project.id)
        .order_by(ImageAsset.created_at.desc())
        .first()
    )
    area_m2, perimeter_m = compute_metric_area_and_perimeter(
        db, multipolygon, image_crs=sample_image.crs if sample_image else None
    )
    if area_m2 <= 1.0:
        raise HTTPException(422, "A área de interesse (AOI) é muito pequena ou degenerada.")

    aoi = AreaOfInterest(
        project_id=project.id,
        name=cleaned_name[:160],
        description=description.strip() if description and description.strip() else None,
        category=cleaned_category,
        geometry=from_shape(multipolygon, srid=4326),
        area_m2=area_m2,
        perimeter_m=perimeter_m,
        source=source,
        properties=properties or {},
    )
    db.add(aoi)
    db.commit()
    db.refresh(aoi)
    return aoi


@router.get("/projects/{project_id}/aois", response_model=list[AoiOut])
def list_project_aois(project_id: uuid.UUID, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Projeto não encontrado.")
    aois = (
        db.query(AreaOfInterest)
        .filter(AreaOfInterest.project_id == project_id)
        .order_by(AreaOfInterest.created_at.desc())
        .all()
    )
    return [serialize_aoi(item) for item in aois]


@router.post("/projects/{project_id}/aois", response_model=AoiOut, status_code=201)
async def create_project_aoi(
    project_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Create an Area of Interest (AOI) for a project.
    Accepts either:
      - application/json (AoiCreate payload with GeoJSON geometry)
      - multipart/form-data (file=.geojson/.json/.gpkg + optional name, description, category)
    """
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Projeto não encontrado.")

    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(422, "Envie um arquivo GeoJSON (.geojson/.json) ou GeoPackage (.gpkg) no campo 'file'.")
        raw_bytes = await upload.read()
        filename = getattr(upload, "filename", None) or "aoi.geojson"
        try:
            mp, source_tag, extracted_props = parse_aoi_upload(filename, raw_bytes)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

        raw_name = str(form.get("name") or "").strip()
        if not raw_name:
            raw_name = (
                str(extracted_props.get("name") or extracted_props.get("nome") or Path(filename).stem).strip()
                or "AOI importada"
            )
        raw_desc = str(form.get("description") or "").strip() or None
        raw_cat = str(form.get("category") or "custom").strip()
        aoi = _persist_aoi(db, project, raw_name, raw_desc, raw_cat, mp, source_tag, extracted_props)
        return serialize_aoi(aoi)

    try:
        body = await request.json()
        payload = AoiCreate.model_validate(body)
    except Exception as exc:
        raise HTTPException(422, f"Payload JSON inválido para AOI: {exc}") from exc

    try:
        mp = normalize_multipolygon_4326(payload.geometry)
    except ValueError as exc:
        raise HTTPException(422, f"Geometria da AOI inválida: {exc}") from exc

    aoi = _persist_aoi(
        db,
        project=project,
        name=payload.name,
        description=payload.description,
        category=payload.category,
        multipolygon=mp,
        source="draw",
        properties=payload.properties,
    )
    return serialize_aoi(aoi)


@router.post("/projects/{project_id}/aois/import", response_model=AoiOut, status_code=201)
async def import_project_aoi_file(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    name: str | None = Form(None),
    description: str | None = Form(None),
    category: str = Form("custom"),
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Projeto não encontrado.")

    try:
        content = await file.read()
        filename = file.filename or "aoi.geojson"
        mp, source_tag, extracted_props = parse_aoi_upload(filename, content)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        await file.close()

    resolved_name = (name or "").strip()
    if not resolved_name:
        resolved_name = (
            str(extracted_props.get("name") or extracted_props.get("nome") or Path(filename).stem).strip()
            or "AOI importada"
        )

    aoi = _persist_aoi(db, project, resolved_name, description, category, mp, source_tag, extracted_props)
    return serialize_aoi(aoi)


@router.delete("/aois/{aoi_id}", status_code=204)
def delete_aoi(aoi_id: uuid.UUID, db: Session = Depends(get_db)):
    aoi = db.get(AreaOfInterest, aoi_id)
    if not aoi:
        raise HTTPException(404, "Área de interesse (AOI) não encontrada.")
    db.delete(aoi)
    db.commit()
    return None


def _resolve_run_context(
    db: Session,
    run_id: uuid.UUID,
    aoi_id: uuid.UUID | None,
) -> tuple[DetectionRun, ImageAsset, Project, AreaOfInterest | None]:
    run = db.get(DetectionRun, run_id)
    if not run:
        raise HTTPException(404, "Execução de detecção não encontrada.")
    image = db.get(ImageAsset, run.image_id)
    if not image:
        raise HTTPException(404, "Imagem associada à detecção não encontrada.")
    project = db.get(Project, run.project_id)
    if not project:
        raise HTTPException(404, "Projeto associado à detecção não encontrado.")

    aoi = None
    if aoi_id is not None:
        aoi = db.get(AreaOfInterest, aoi_id)
        if not aoi:
            raise HTTPException(404, "Área de interesse (AOI) não encontrada.")
    return run, image, project, aoi


@router.get("/detections/{run_id}/summary", response_model=DetectionSummaryOut)
def get_detection_summary(
    run_id: uuid.UUID,
    aoi_id: uuid.UUID | None = Query(default=None),
    include_rejected: bool = Query(default=False),
    min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
    db: Session = Depends(get_db),
):
    run, image, _project, aoi = _resolve_run_context(db, run_id, aoi_id)
    return compute_detection_summary(
        db=db,
        run=run,
        image=image,
        aoi=aoi,
        include_rejected=include_rejected,
        min_confidence=min_confidence,
    )


@router.get("/projects/{project_id}/analytics", response_model=ProjectAnalyticsOut)
def get_project_analytics(
    project_id: uuid.UUID,
    include_rejected: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Projeto não encontrado.")
    return compute_project_analytics(db=db, project=project, include_rejected=include_rejected)


@router.get("/detections/{run_id}/export")
def export_detection_roofs(
    run_id: uuid.UUID,
    format: Literal["geojson", "csv", "gpkg", "shp"] = Query(default="geojson"),
    aoi_id: uuid.UUID | None = Query(default=None),
    include_rejected: bool = Query(default=False),
    min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
    db: Session = Depends(get_db),
):
    run, image, _project, aoi = _resolve_run_context(db, run_id, aoi_id)

    try:
        if format == "geojson":
            raw, filename, media_type = build_geojson_export(db, run, image, aoi, include_rejected, min_confidence)
        elif format == "csv":
            raw, filename, media_type = build_csv_export(db, run, image, aoi, include_rejected, min_confidence)
        elif format == "gpkg":
            raw, filename, media_type = build_gpkg_export(db, run, image, aoi, include_rejected, min_confidence)
        elif format == "shp":
            raw, filename, media_type = build_shapefile_zip_export(
                db, run, image, aoi, include_rejected, min_confidence
            )
        else:
            raise HTTPException(400, f"Formato de exportação não suportado: {format}")
    except RuntimeError as exc:
        raise HTTPException(500, str(exc)) from exc

    return Response(
        content=raw,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/detections/{run_id}/report.pdf")
def export_detection_pdf_report(
    run_id: uuid.UUID,
    aoi_id: uuid.UUID | None = Query(default=None),
    include_rejected: bool = Query(default=False),
    min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
    db: Session = Depends(get_db),
):
    run, image, project, aoi = _resolve_run_context(db, run_id, aoi_id)
    try:
        raw, filename, media_type = build_pdf_report(
            db=db,
            run=run,
            image=image,
            project=project,
            aoi=aoi,
            include_rejected=include_rejected,
            min_confidence=min_confidence,
        )
    except Exception as exc:
        raise HTTPException(500, f"Falha ao gerar relatório PDF: {exc}") from exc

    return Response(
        content=raw,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
