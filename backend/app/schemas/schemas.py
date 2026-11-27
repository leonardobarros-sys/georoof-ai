from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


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


ReviewStatus = Literal["unreviewed", "approved", "rejected", "edited"]
RoofSource = Literal["ai", "manual"]
AnalysisProfile = Literal["fast", "balanced", "high_precision"]


class DetectionRunCreate(BaseModel):
    analysis_profile: AnalysisProfile = "balanced"
    confidence_threshold: float | None = Field(default=None, ge=0.05, le=0.95)
    min_area_m2: float = Field(default=4.0, ge=0.5, le=5000.0)
    filter_vegetation: bool = True
    regularize_polygons: bool = True
    aoi_geojson: dict | None = None
    force_low_resolution: bool = False


class DetectionRunOut(BaseModel):
    id: UUID
    project_id: UUID
    image_id: UUID
    job_id: UUID | None
    model_name: str
    model_version: str
    params: dict
    status: str
    total_roofs: int
    approved_count: int = 0
    rejected_count: int = 0
    edited_count: int = 0
    manual_count: int = 0
    total_area_m2: float = 0.0
    created_at: datetime


class DetectionTriggerOut(BaseModel):
    run: DetectionRunOut
    job: ProcessingJobOut
    warning: str | None = None


class RoofPolygonCreate(BaseModel):
    geometry: dict
    review_status: Literal["unreviewed", "approved"] = "approved"
    properties: dict = Field(default_factory=dict)


class RoofPolygonUpdate(BaseModel):
    geometry: dict | None = None
    review_status: ReviewStatus | None = None
    properties: dict | None = None


class RoofFeatureProperties(BaseModel):
    id: UUID
    run_id: UUID
    project_id: UUID
    image_id: UUID
    confidence: float | None
    area_m2: float
    perimeter_m: float
    source: RoofSource
    review_status: ReviewStatus
    extra: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class RoofFeatureOut(BaseModel):
    type: Literal["Feature"] = "Feature"
    id: UUID
    geometry: dict
    properties: RoofFeatureProperties


class RoofFeatureCollectionOut(BaseModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    run_id: UUID
    total_count: int
    features: list[RoofFeatureOut]


# ---------------------------------------------------------------------------
# Stage D5 — Areas of Interest (AOIs), Analytics & Exports
# ---------------------------------------------------------------------------

AoiCategory = Literal["bairro", "quadra", "lote", "setor_censitario", "custom"]
AoiSource = Literal["draw", "geojson", "gpkg"]


class AoiCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str | None = None
    category: AoiCategory = "custom"
    geometry: dict
    properties: dict = Field(default_factory=dict)


class AoiOut(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    description: str | None = None
    category: str
    area_m2: float
    area_ha: float
    perimeter_m: float
    source: str
    properties: dict = Field(default_factory=dict)
    geometry_geojson: dict
    created_at: datetime
    updated_at: datetime


class AreaBucketOut(BaseModel):
    key: str
    label: str
    min_m2: float
    max_m2: float | None = None
    count: int
    total_area_m2: float
    percentage: float


class AoiSummaryRefOut(BaseModel):
    id: UUID
    name: str
    category: str
    area_m2: float
    area_ha: float


class AoiBreakdownItemOut(BaseModel):
    aoi_id: UUID
    aoi_name: str
    category: str
    aoi_area_m2: float
    aoi_area_ha: float
    roof_count: int
    built_area_m2: float
    built_area_ha: float
    occupation_rate_pct: float
    mean_roof_area_m2: float


class DetectionSummaryOut(BaseModel):
    run_id: UUID
    project_id: UUID
    image_id: UUID
    image_filename: str
    image_crs: str
    resolution_meters_approx: float | None = None
    acquisition_date: datetime | None = None
    model_name: str
    model_version: str
    analysis_profile: str | None = None
    created_at: datetime
    include_rejected: bool = False
    aoi: AoiSummaryRefOut | None = None
    total_roofs: int
    rejected_roofs: int
    approved_roofs: int
    edited_roofs: int
    unreviewed_roofs: int
    manual_roofs: int
    total_area_m2: float
    total_area_ha: float
    total_perimeter_m: float
    mean_area_m2: float
    median_area_m2: float
    min_area_m2: float
    max_area_m2: float
    aoi_area_m2: float | None = None
    aoi_area_ha: float | None = None
    occupation_rate_pct: float | None = None
    area_distribution: list[AreaBucketOut] = Field(default_factory=list)
    aoi_breakdown: list[AoiBreakdownItemOut] = Field(default_factory=list)


class ProjectImageAnalyticsItemOut(BaseModel):
    image_id: UUID
    image_filename: str
    acquisition_date: datetime | None = None
    resolution_meters_approx: float | None = None
    latest_run_id: UUID | None = None
    model_name: str | None = None
    run_created_at: datetime | None = None
    roof_count: int = 0
    built_area_m2: float = 0.0
    built_area_ha: float = 0.0
    mean_area_m2: float = 0.0


class ProjectAnalyticsOut(BaseModel):
    project_id: UUID
    project_name: str
    municipality: str | None = None
    state: str | None = None
    include_rejected: bool = False
    total_images: int
    analyzed_images: int
    total_aois: int
    total_roofs: int
    total_area_m2: float
    total_area_ha: float
    mean_area_m2: float
    median_area_m2: float
    area_distribution: list[AreaBucketOut] = Field(default_factory=list)
    images: list[ProjectImageAnalyticsItemOut] = Field(default_factory=list)
    aoi_breakdown: list[AoiBreakdownItemOut] = Field(default_factory=list)
