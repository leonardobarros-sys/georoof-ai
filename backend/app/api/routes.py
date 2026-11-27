import shutil
import uuid
from pathlib import Path
from datetime import datetime, date, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile, File, Form
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from geoalchemy2.shape import to_shape
from app.db.session import get_db
from app.models.models import Project, ImageAsset
from app.schemas.schemas import (
    ProjectCreate,
    ProjectUpdate,
    ProjectOut,
    ImageUpdate,
    ImageOut,
    TileJSONOut,
)
from app.services.raster_service import inspect_geotiff, RasterValidationError
from app.services.tile_service import (
    build_tilejson,
    ensure_visual_raster,
    get_or_create_preview_png,
    make_etag,
    render_xyz_tile,
)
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
        "resolution_meters_approx": item.resolution_meters_approx,
        "acquisition_date": item.acquisition_date,
        "created_at": item.created_at,
        "footprint_geojson": footprint,
    }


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
    return {"status": "ok", "service": "georoof-api", "database": "connected"}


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

        # Prepara versão visual COG e preview (será movido para worker assíncrono na Etapa D3)
        try:
            ensure_visual_raster(str(item.id), target)
        except Exception:
            pass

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
