export type Project = {
  id: string
  name: string
  description?: string | null
  municipality?: string | null
  state?: string | null
  created_at: string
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
  acquisition_date: string | null
  created_at: string
  footprint_geojson: {
    type: 'Polygon'
    coordinates: number[][][]
  } | null
}
