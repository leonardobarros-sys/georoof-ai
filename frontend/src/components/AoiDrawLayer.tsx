import { useEffect, useRef } from 'react'
import { useMap } from 'react-leaflet'
import L from 'leaflet'
import '@geoman-io/leaflet-geoman-free'
import '@geoman-io/leaflet-geoman-free/dist/leaflet-geoman.css'
import type { AreaOfInterest, FootprintPolygon } from '../types'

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
  savedAois?: AreaOfInterest[]
  selectedSavedAoiId?: string | null
  onSelectSavedAoi?: (aoiId: string | null) => void
  drawShape: AoiDrawShape
  onAoiCreated: (geometry: FootprintPolygon) => void
  onDrawCancelled: () => void
}

export function AoiDrawLayer({
  aoi,
  savedAois = [],
  selectedSavedAoiId = null,
  onSelectSavedAoi,
  drawShape,
  onAoiCreated,
  onDrawCancelled,
}: AoiDrawLayerProps) {
  const map = useMap()
  const draftGroupRef = useRef<L.FeatureGroup | null>(null)
  const savedGroupRef = useRef<L.FeatureGroup | null>(null)
  const callbacksRef = useRef({ onAoiCreated, onDrawCancelled, onSelectSavedAoi })

  useEffect(() => {
    callbacksRef.current = { onAoiCreated, onDrawCancelled, onSelectSavedAoi }
  }, [onAoiCreated, onDrawCancelled, onSelectSavedAoi])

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

    const savedGroup = L.featureGroup().addTo(map)
    const draftGroup = L.featureGroup().addTo(map)
    savedGroupRef.current = savedGroup
    draftGroupRef.current = draftGroup

    return () => {
      savedGroup.clearLayers()
      draftGroup.clearLayers()
      map.removeLayer(savedGroup)
      map.removeLayer(draftGroup)
      savedGroupRef.current = null
      draftGroupRef.current = null
    }
  }, [map])

  // Render persisted project AOIs (Polygon or MultiPolygon)
  useEffect(() => {
    const group = savedGroupRef.current
    if (!group) return
    group.clearLayers()

    for (const item of savedAois) {
      const isSelected = item.id === selectedSavedAoiId
      const geoLayer = L.geoJSON(item.geometry_geojson, {
        pane: 'aoi-overlay',
        style: {
          color: isSelected ? '#6d28d9' : '#64748b',
          weight: isSelected ? 3 : 1.75,
          opacity: isSelected ? 0.98 : 0.72,
          dashArray: isSelected ? undefined : '6 5',
          fillColor: isSelected ? '#8b5cf6' : '#94a3b8',
          fillOpacity: isSelected ? 0.14 : 0.04,
        },
        interactive: !drawShape,
      })

      geoLayer.bindTooltip(
        `<strong>${item.name}</strong> · ${formatAreaShort(item.area_m2)}`,
        {
          direction: 'top',
          sticky: true,
        }
      )

      if (!drawShape) {
        geoLayer.on('click', () => {
          callbacksRef.current.onSelectSavedAoi?.(isSelected ? null : item.id)
        })
      }

      geoLayer.addTo(group)
    }
  }, [savedAois, selectedSavedAoiId, drawShape])

  // Render temporary drawn AOI crop polygon on the map
  useEffect(() => {
    const group = draftGroupRef.current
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
