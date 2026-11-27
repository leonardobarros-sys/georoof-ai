from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict


class ProjectCreate(BaseModel):
    name: str
    description: str | None = None
    municipality: str | None = None
    state: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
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


class ImageUpdate(BaseModel):
    original_filename: str | None = None
    acquisition_date: datetime | str | None = None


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
    dtype: str | None = None
    nodata_value: float | None = None
    is_cog: bool = False
    resolution_meters_approx: float | None = None
    acquisition_date: datetime | None
    created_at: datetime
    footprint_geojson: dict | None = None


class TileJSONOut(BaseModel):
    tilejson: str
    name: str
    scheme: str
    tiles: list[str]
    bounds: list[float]
    center: list[float]
    minzoom: int
    maxzoom: int
    tile_size: int


class ProcessingJobOut(BaseModel):
    id: UUID
    project_id: UUID
    image_id: UUID | None
    image_filename: str | None = None
    job_type: str
    status: str
    progress: int
    params: dict
    result_summary: dict | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
