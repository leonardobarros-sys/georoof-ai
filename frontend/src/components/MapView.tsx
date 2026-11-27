import { useEffect, useMemo, useState } from 'react'
import { MapContainer, TileLayer, GeoJSON, Pane, useMap } from 'react-leaflet'
import L, { type LatLngBoundsExpression } from 'leaflet'
import {
  MapPinned,
  Crosshair,
  Eye,
  EyeOff,
  Layers,
  Map as MapIcon,
  Scissors,
  Signpost,
} from 'lucide-react'
import type { ImageAsset, TileJSON } from '../types'
import { fetchTileJson, getImageTileUrlTemplate } from '../services/api'

type BasemapId = 'osm' | 'satellite' | 'neutral'

const BASEMAPS: Record<
  BasemapId,
  { label: string; url: string | null; attribution: string; maxNativeZoom: number }
> = {
  osm: {
    label: 'OpenStreetMap',
    url: 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    maxNativeZoom: 19,
  },
  satellite: {
    label: 'Satélite',
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    attribution: 'Tiles &copy; Esri',
    maxNativeZoom: 19,
  },
  neutral: {
    label: 'Neutro',
    url: null,
    attribution: '',
    maxNativeZoom: 23,
  },
}

const LABELS_TRANSPORT_URL =
  'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}'
const LABELS_PLACES_URL =
  'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}'

function FitBounds({
  image,
  fitTrigger,
}: {
  image: ImageAsset | null
  fitTrigger: number
}) {
  const map = useMap()
  useEffect(() => {
    if (!image?.footprint_geojson) return
    const layer = L.geoJSON(image.footprint_geojson)
    const bounds = layer.getBounds()
    if (bounds.isValid()) {
      map.fitBounds(bounds.pad(0.15), { maxZoom: 20 })
    }
  }, [image, fitTrigger, map])
  return null
}

type MapViewProps = {
  selectedImage: ImageAsset | null
  refreshKey?: number
}

export function MapView({ selectedImage, refreshKey = 0 }: MapViewProps) {
  const [basemap, setBasemap] = useState<BasemapId>('osm')
  const [showRaster, setShowRaster] = useState(true)
  const [trimCollar, setTrimCollar] = useState(true)
  const [showLabels, setShowLabels] = useState(true)
  const [showFootprint, setShowFootprint] = useState(true)
  const [rasterOpacity, setRasterOpacity] = useState(1)
  const [fitTrigger, setFitTrigger] = useState(0)
  const [tileJson, setTileJson] = useState<TileJSON | null>(null)
  const [tileLoading, setTileLoading] = useState(false)

  useEffect(() => {
    if (!selectedImage) {
      setTileJson(null)
      setTileLoading(false)
      return
    }

    let cancelled = false
    setTileLoading(true)
    fetchTileJson(selectedImage.id)
      .then(data => {
        if (!cancelled) setTileJson(data)
      })
      .catch(() => {
        if (!cancelled) setTileJson(null)
      })
      .finally(() => {
        if (!cancelled) setTileLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [selectedImage, refreshKey])

  const rasterBounds: LatLngBoundsExpression | undefined = useMemo(() => {
    if (!tileJson) return undefined
    const [west, south, east, north] = tileJson.bounds
    return [
      [south, west],
      [north, east],
    ]
  }, [tileJson])

  const activeBasemap = BASEMAPS[basemap]

  return (
    <div className="panel map-panel">
      <div className="panel-heading">
        <div>
          <h2>Visualização geográfica</h2>
          <p>
            {selectedImage
              ? tileLoading
                ? 'Preparando pirâmides COG e tiles XYZ...'
                : tileJson
                  ? `Camada GeoTIFF ativa · Zoom nativo até Z${tileJson.maxzoom}`
                  : 'Extensão espacial da imagem selecionada'
              : 'Extensão espacial e sobreposição GeoTIFF'}
          </p>
        </div>
        <div className="map-heading-tags">
          {tileJson && <span className="tag">XYZ · Z{tileJson.minzoom}–{tileJson.maxzoom}</span>}
          <span className="tag">EPSG:4326</span>
        </div>
      </div>

      <div className="map-controls" role="toolbar" aria-label="Controles de camadas do mapa">
        <div className="control-group">
          <span className="control-label">
            <MapIcon size={12} /> Mapa base
          </span>
          <div className="segmented-control">
            {(Object.keys(BASEMAPS) as BasemapId[]).map(key => (
              <button
                key={key}
                type="button"
                className={basemap === key ? 'seg-btn active' : 'seg-btn'}
                onClick={() => setBasemap(key)}
              >
                {BASEMAPS[key].label}
              </button>
            ))}
          </div>
        </div>

        <div className="control-group">
          <button
            type="button"
            className={`toggle-pill ${showRaster ? 'active' : ''}`}
            disabled={!selectedImage}
            onClick={() => setShowRaster(v => !v)}
            title="Mostrar ou ocultar imagem GeoTIFF"
          >
            {showRaster ? <Eye size={13} /> : <EyeOff size={13} />} Raster
          </button>

          <button
            type="button"
            className={`toggle-pill ${trimCollar ? 'active' : ''}`}
            disabled={!selectedImage || !showRaster}
            onClick={() => setTrimCollar(v => !v)}
            title="Remover automaticamente fundo branco/preto das bordas externas do recorte"
          >
            <Scissors size={13} /> Sem fundo
          </button>

          <button
            type="button"
            className={`toggle-pill ${showLabels ? 'active' : ''}`}
            onClick={() => setShowLabels(v => !v)}
            title="Exibir nomes de ruas, bairros e rodovias sobre a imagem"
          >
            <Signpost size={13} /> Ruas
          </button>

          <button
            type="button"
            className={`toggle-pill ${showFootprint ? 'active' : ''}`}
            disabled={!selectedImage}
            onClick={() => setShowFootprint(v => !v)}
            title="Mostrar ou ocultar contorno (footprint)"
          >
            <Layers size={13} /> Footprint
          </button>
        </div>

        <div className="control-group opacity-control">
          <label htmlFor="raster-opacity-slider" className="control-label">
            Opacidade <strong>{Math.round(rasterOpacity * 100)}%</strong>
          </label>
          <input
            id="raster-opacity-slider"
            type="range"
            min={0}
            max={100}
            value={Math.round(rasterOpacity * 100)}
            disabled={!selectedImage || !showRaster}
            onChange={e => setRasterOpacity(Number(e.target.value) / 100)}
          />
        </div>

        <button
          type="button"
          className="secondary-btn small-btn fit-btn"
          disabled={!selectedImage}
          onClick={() => setFitTrigger(n => n + 1)}
          title="Centralizar mapa na imagem selecionada"
        >
          <Crosshair size={14} /> Centralizar
        </button>
      </div>

      <div className={`map-wrap ${basemap === 'neutral' ? 'neutral-canvas' : ''}`}>
        <MapContainer
          center={[-3.9, -45.7]}
          zoom={12}
          maxZoom={23}
          scrollWheelZoom
          className="map"
        >
          {activeBasemap.url && (
            <TileLayer
              key={basemap}
              attribution={activeBasemap.attribution}
              url={activeBasemap.url}
              maxNativeZoom={activeBasemap.maxNativeZoom}
              maxZoom={23}
              zIndex={1}
            />
          )}

          {selectedImage && tileJson && showRaster && (
            <TileLayer
              key={`${selectedImage.id}-${tileJson.maxzoom}-${trimCollar ? 'trim' : 'raw'}-${refreshKey}`}
              url={getImageTileUrlTemplate(selectedImage.id, trimCollar, refreshKey)}
              bounds={rasterBounds}
              minNativeZoom={tileJson.minzoom}
              maxNativeZoom={tileJson.maxzoom}
              maxZoom={23}
              opacity={rasterOpacity}
              zIndex={10}
            />
          )}

          {selectedImage?.footprint_geojson && showFootprint && (
            <GeoJSON
              key={`${selectedImage.id}-${showRaster ? 'outline' : 'fill'}`}
              data={selectedImage.footprint_geojson}
              style={{
                color: '#16a36a',
                weight: 2,
                fillColor: '#22c783',
                fillOpacity: showRaster ? 0.04 : 0.18,
              }}
            />
          )}

          {showLabels && (
            <Pane name="labels-overlay" style={{ zIndex: 450, pointerEvents: 'none' }}>
              <TileLayer
                url={LABELS_TRANSPORT_URL}
                attribution="Labels &copy; Esri"
                maxNativeZoom={19}
                maxZoom={23}
                opacity={0.92}
              />
              <TileLayer
                url={LABELS_PLACES_URL}
                maxNativeZoom={19}
                maxZoom={23}
                opacity={0.92}
              />
            </Pane>
          )}

          <FitBounds image={selectedImage} fitTrigger={fitTrigger} />
        </MapContainer>

        {!selectedImage && (
          <div className="map-empty">
            <MapPinned size={30} />
            <strong>Nenhuma imagem selecionada</strong>
            <span>Importe um GeoTIFF para visualizar a imagem e sua extensão no mapa.</span>
          </div>
        )}
      </div>
    </div>
  )
}
