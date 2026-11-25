import uuid
from pathlib import Path
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from geoalchemy2.shape import to_shape
from app.db.session import get_db
from app.models.models import Project, ImageAsset
from app.schemas.schemas import ProjectCreate, ProjectOut, ImageOut
from app.services.raster_service import inspect_geotiff, RasterValidationError
from app.core.config import settings

router = APIRouter(prefix="/api")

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
        "acquisition_date": item.acquisition_date,
        "created_at": item.created_at,
        "footprint_geojson": footprint,
    }

@router.get("/images")
def list_images(project_id: uuid.UUID | None = None, db: Session = Depends(get_db)):
    query = db.query(ImageAsset)
    if project_id:
        query = query.filter(ImageAsset.project_id == project_id)
    items = query.order_by(ImageAsset.created_at.desc()).all()
    return [serialize_image(item) for item in items]

@router.post("/images/upload", status_code=201)
async def upload_image(
    project_id: uuid.UUID = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Projeto não encontrado.")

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
            footprint=metadata["footprint"],
        )
        db.add(item)
        db.commit()
        db.refresh(item)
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

@router.get("/images/{image_id}")
def get_image(image_id: uuid.UUID, db: Session = Depends(get_db)):
    item = db.get(ImageAsset, image_id)
    if not item:
        raise HTTPException(404, "Imagem não encontrada.")
    return serialize_image(item)

@router.get("/images/{image_id}/download")
def download_image(image_id: uuid.UUID, db: Session = Depends(get_db)):
    item = db.get(ImageAsset, image_id)
    if not item or not Path(item.file_path).exists():
        raise HTTPException(404, "Arquivo não encontrado.")
    return FileResponse(item.file_path, filename=item.original_filename, media_type="image/tiff")
