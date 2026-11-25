from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict

class ProjectCreate(BaseModel):
    name: str
    description: str | None = None
    municipality: str | None = None
    state: str | None = None

class ProjectOut(BaseModel):
    id: UUID
    name: str
    description: str | None
    municipality: str | None
    state: str | None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class ImageOut(BaseModel):
    id: UUID
    project_id: UUID
    original_filename: str
    file_size_bytes: int
    width: int
    height: int
    band_count: int
    crs: str
    bounds_native: dict
    resolution_x: float | None
    resolution_y: float | None
    resolution_unit: str
    acquisition_date: datetime | None
    created_at: datetime
    footprint_geojson: dict | None = None
