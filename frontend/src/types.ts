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
