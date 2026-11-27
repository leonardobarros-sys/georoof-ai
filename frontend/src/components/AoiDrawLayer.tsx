import { useEffect, useRef } from 'react'
import { useMap } from 'react-leaflet'
import L from 'leaflet'
import '@geoman-io/leaflet-geoman-free'
import '@geoman-io/leaflet-geoman-free/dist/leaflet-geoman.css'
import type { FootprintPolygon } from '../types'

export type AoiDrawShape = 'rectangle' | 'polygon' | null

interface GeomanMapApi {
  setLang?: (lang: string) => void
  enableDraw: (shape: string, options?: Record<string, unknown>) => void
  disableDraw: () => void
}

function getMapPm(map: L.Map): GeomanMapApi | undefined {
  return (map as unknown as { pm?: GeomanMapApi }).pm
}

function polygonToLatLngs(geometry: FootprintPolygon): L.LatLngExpression[][] {
  return geometry.coordinates.map(ring => ring.map(([lng, lat]) => [lat, lng] as L.LatLngExpression))
}

function extractPolygonGeometry(layer: L.Polygon): FootprintPolygon | null {
  const geo = layer.toGeoJSON()
  if (geo.geometry.type !== 'Polygon') return null
  return {
    type: 'Polygon',
    coordinates: geo.geometry.coordinates,
  }
}

/** Fast approximate geodesic area in m² for an EPSG:4326 Polygon ring (spherical excess). */
export function estimatePolygonAreaM2(geometry: FootprintPolygon | null): number {
  if (!geometry?.coordinates?.length) return 0
  const ring = geometry.coordinates[0]
  if (!ring || ring.length < 4) return 0

  const R = 6378137.0
  const rad = Math.PI / 180.0
  let total = 0
  for (let i = 0; i < ring.length - 1; i++) {
    const [lon1, lat1] = ring[i]
    const [lon2, lat2] = ring[i + 1]
    total += (lon2 - lon1) * rad * (2 + Math.sin(lat1 * rad) + Math.sin(lat2 * rad))
  }
  return Math.abs((total * R * R) / 2.0)
}

export function formatAreaShort(areaM2: number): string {
  if (areaM2 >= 10000) {
    return `${(areaM2 / 10000).toFixed(2)} ha`
  }
  return `${Math.round(areaM2).toLocaleString('pt-BR')} m²`
}

type AoiDrawLayerProps = {
  aoi: FootprintPolygon | null
  drawShape: AoiDrawShape
  onAoiCreated: (geometry: FootprintPolygon) => void
  onDrawCancelled: () => void
}

export function AoiDrawLayer({
  aoi,
  drawShape,
  onAoiCreated,
  onDrawCancelled,
}: AoiDrawLayerProps) {
  const map = useMap()
  const groupRef = useRef<L.FeatureGroup | null>(null)
  const callbacksRef = useRef({ onAoiCreated, onDrawCancelled })

  useEffect(() => {
    callbacksRef.current = { onAoiCreated, onDrawCancelled }
  }, [onAoiCreated, onDrawCancelled])

  useEffect(() => {
    let pane = map.getPane('aoi-overlay')
    if (!pane) {
      pane = map.createPane('aoi-overlay')
      pane.style.zIndex = '435'
    }

    try {
      getMapPm(map)?.setLang?.('pt_br')
    } catch {
      // Ignore if locale key is unavailable
    }

    const group = L.featureGroup().addTo(map)
    groupRef.current = group

    return () => {
      group.clearLayers()
      map.removeLayer(group)
      groupRef.current = null
    }
  }, [map])

  // Render persisted AOI polygon on the map
  useEffect(() => {
    const group = groupRef.current
    if (!group) return
    group.clearLayers()

    if (!aoi) return

    const layer = L.polygon(polygonToLatLngs(aoi), {
      pane: 'aoi-overlay',
      color: '#0284c7',
      weight: 2.5,
      opacity: 0.95,
      dashArray: '8 5',
      fillColor: '#38bdf8',
      fillOpacity: 0.12,
      interactive: false,
    })
    layer.addTo(group)
  }, [aoi])

  // Manage Geoman rectangle/polygon draw mode for AOI crop selection
  useEffect(() => {
    const pmMap = getMapPm(map)
    if (!pmMap || !drawShape) return

    map.closePopup()

    const geomanShape = drawShape === 'rectangle' ? 'Rectangle' : 'Polygon'
    pmMap.enableDraw(geomanShape, {
      snappable: false,
      finishOn: drawShape === 'polygon' ? 'dblclick' : undefined,
      allowSelfIntersection: false,
      templineStyle: { color: '#0284c7', weight: 2.5, dashArray: [6, 4] },
      hintlineStyle: { color: '#0284c7', dashArray: [4, 4], weight: 2 },
      pathOptions: {
        color: '#0284c7',
        fillColor: '#38bdf8',
        fillOpacity: 0.18,
        weight: 2.5,
        dashArray: '8 5',
      },
    })

    const handleCreate: L.LeafletEventHandlerFn = e => {
      const createdLayer = (e as unknown as { layer?: L.Layer }).layer
      if (createdLayer) {
        map.removeLayer(createdLayer)
      }
      pmMap.disableDraw()

      if (createdLayer instanceof L.Polygon) {
        const geometry = extractPolygonGeometry(createdLayer)
        if (geometry) {
          callbacksRef.current.onAoiCreated(geometry)
          return
        }
      }
      callbacksRef.current.onDrawCancelled()
    }

    map.on('pm:create', handleCreate)

    return () => {
      map.off('pm:create', handleCreate)
      pmMap.disableDraw()
    }
  }, [drawShape, map])

  return null
}
