import type { GeoJsonObject } from 'geojson'

export type Project = {
  id: string
  name: string
  description?: string | null
  municipality?: string | null
  state?: string | null
  created_at: string
}

export type ProjectPayload = {
  name: string
  description?: string | null
  municipality?: string | null
  state?: string | null
}

export type ProjectUpdatePayload = Partial<ProjectPayload>

export type FootprintPolygon = GeoJsonObject & {
  type: 'Polygon'
  coordinates: number[][][]
}

export type ImageAsset = {
  id: string
  project_id: string
  original_filename: string
  file_size_bytes: number
  width: number
  height: number
  band_count: number
  crs: string
  bounds_native: { left: number; bottom: number; right: number; top: number }
  resolution_x: number | null
  resolution_y: number | null
  resolution_unit: string
  dtype: string | null
  nodata_value: number | null
  is_cog: boolean
  resolution_meters_approx: number | null
  acquisition_date: string | null
  created_at: string
  footprint_geojson: FootprintPolygon | null
}

export type ImageUpdatePayload = {
  original_filename?: string
  acquisition_date?: string | null
}

export type TileJSON = {
  tilejson: string
  name: string
  scheme: string
  tiles: string[]
  bounds: [number, number, number, number]
  center: [number, number, number]
  minzoom: number
  maxzoom: number
  tile_size: number
}

export type JobStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
export type JobType = 'cog_generation' | 'roof_detection' | 'change_detection' | 'export'

export type ProcessingJob = {
  id: string
  project_id: string
  image_id: string | null
  image_filename: string | null
  job_type: JobType | string
  status: JobStatus
  progress: number
  params: Record<string, unknown>
  result_summary: Record<string, unknown> | null
  error_message: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export type ReviewStatus = 'unreviewed' | 'approved' | 'rejected' | 'edited'
export type RoofSource = 'ai' | 'manual'
export type AnalysisProfile = 'fast' | 'balanced' | 'high_precision'

export type DetectionRunParams = {
  analysis_profile?: AnalysisProfile
  confidence_threshold?: number
  min_area_m2?: number
  filter_vegetation?: boolean
  regularize_polygons?: boolean
  aoi_geojson?: FootprintPolygon | null
  force_low_resolution?: boolean
}

export type DetectionRun = {
  id: string
  project_id: string
  image_id: string
  job_id: string | null
  model_name: string
  model_version: string
  params: Record<string, unknown>
  status: JobStatus | string
  total_roofs: number
  approved_count: number
  rejected_count: number
  edited_count: number
  manual_count: number
  total_area_m2: number
  created_at: string
}

export type DetectionTriggerResponse = {
  run: DetectionRun
  job: ProcessingJob
  warning: string | null
}

export type RoofFeatureProperties = {
  id: string
  run_id: string
  project_id: string
  image_id: string
  confidence: number | null
  area_m2: number
  perimeter_m: number
  source: RoofSource
  review_status: ReviewStatus
  extra: Record<string, unknown>
  created_at: string
  updated_at: string
}

export type RoofFeature = {
  type: 'Feature'
  id: string
  geometry: FootprintPolygon
  properties: RoofFeatureProperties
}

export type RoofFeatureCollection = {
  type: 'FeatureCollection'
  run_id: string
  total_count: number
  features: RoofFeature[]
}

export type RoofPolygonCreatePayload = {
  geometry: FootprintPolygon
  review_status?: 'unreviewed' | 'approved'
  properties?: Record<string, unknown>
}

export type RoofPolygonUpdatePayload = {
  geometry?: FootprintPolygon
  review_status?: ReviewStatus
  properties?: Record<string, unknown>
}

export type WorkspaceTab = 'workspace' | 'analytics'

export type MultiFootprintGeometry = GeoJsonObject & {
  type: 'Polygon' | 'MultiPolygon'
  coordinates: number[][][] | number[][][][]
}

export type AoiCategory = 'bairro' | 'quadra' | 'lote' | 'setor_censitario' | 'custom'
export type ExportFormat = 'geojson' | 'csv' | 'gpkg' | 'shp'

export type AreaOfInterest = {
  id: string
  project_id: string
  name: string
  description?: string | null
  category: AoiCategory | string
  area_m2: number
  area_ha: number
  perimeter_m: number
  source: string
  properties: Record<string, unknown>
  geometry_geojson: MultiFootprintGeometry
  created_at: string
  updated_at: string
}

export type AoiCreatePayload = {
  name: string
  description?: string | null
  category?: AoiCategory
  geometry: MultiFootprintGeometry
  properties?: Record<string, unknown>
}

export type AreaBucket = {
  key: string
  label: string
  min_m2: number
  max_m2: number | null
  count: number
  total_area_m2: number
  percentage: number
}

export type AoiSummaryRef = {
  id: string
  name: string
  category: string
  area_m2: number
  area_ha: number
}

export type AoiBreakdownItem = {
  aoi_id: string
  aoi_name: string
  category: string
  aoi_area_m2: number
  aoi_area_ha: number
  roof_count: number
  built_area_m2: number
  built_area_ha: number
  occupation_rate_pct: number
  mean_roof_area_m2: number
}

export type DetectionSummary = {
  run_id: string
  project_id: string
  image_id: string
  image_filename: string
  image_crs: string
  resolution_meters_approx: number | null
  acquisition_date: string | null
  model_name: string
  model_version: string
  analysis_profile: string | null
  created_at: string
  include_rejected: boolean
  aoi: AoiSummaryRef | null
  total_roofs: number
  rejected_roofs: number
  approved_roofs: number
  edited_roofs: number
  unreviewed_roofs: number
  manual_roofs: number
  total_area_m2: number
  total_area_ha: number
  total_perimeter_m: number
  mean_area_m2: number
  median_area_m2: number
  min_area_m2: number
  max_area_m2: number
  aoi_area_m2: number | null
  aoi_area_ha: number | null
  occupation_rate_pct: number | null
  area_distribution: AreaBucket[]
  aoi_breakdown: AoiBreakdownItem[]
}

export type ProjectImageAnalyticsItem = {
  image_id: string
  image_filename: string
  acquisition_date: string | null
  resolution_meters_approx: number | null
  latest_run_id: string | null
  model_name: string | null
  run_created_at: string | null
  roof_count: number
  built_area_m2: number
  built_area_ha: number
  mean_area_m2: number
}

export type ProjectAnalytics = {
  project_id: string
  project_name: string
  municipality: string | null
  state: string | null
  include_rejected: boolean
  total_images: number
  analyzed_images: number
  total_aois: number
  total_roofs: number
  total_area_m2: number
  total_area_ha: number
  mean_area_m2: number
  median_area_m2: number
  area_distribution: AreaBucket[]
  images: ProjectImageAnalyticsItem[]
  aoi_breakdown: AoiBreakdownItem[]
}
