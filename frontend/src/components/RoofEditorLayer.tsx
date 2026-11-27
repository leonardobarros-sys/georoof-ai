import { useEffect, useRef, type MutableRefObject } from 'react'
import { useMap } from 'react-leaflet'
import L from 'leaflet'
import '@geoman-io/leaflet-geoman-free'
import '@geoman-io/leaflet-geoman-free/dist/leaflet-geoman.css'
import type {
  FootprintPolygon,
  ReviewStatus,
  RoofFeature,
  RoofPolygonUpdatePayload,
} from '../types'

interface GeomanMapApi {
  setLang?: (lang: string) => void
  enableDraw: (shape: string, options?: Record<string, unknown>) => void
  disableDraw: () => void
  globalDrawModeEnabled?: () => boolean
}

interface GeomanLayerApi {
  enable: (options?: Record<string, unknown>) => void
  disable: () => void
  enabled: () => boolean
}

function getMapPm(map: L.Map): GeomanMapApi | undefined {
  return (map as unknown as { pm?: GeomanMapApi }).pm
}

function getLayerPm(layer: L.Polygon): GeomanLayerApi | undefined {
  return (layer as unknown as { pm?: GeomanLayerApi }).pm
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

const STATUS_LABELS: Record<ReviewStatus, string> = {
  unreviewed: 'Não revisado',
  approved: 'Aprovado',
  rejected: 'Rejeitado',
  edited: 'Editado',
}

function getRoofStyle(
  feature: RoofFeature,
  isSelected: boolean,
  isEditing: boolean
): L.PathOptions {
  const { review_status: status, confidence } = feature.properties
  let color = '#ef4444'
  let fillColor = '#ef4444'
  let fillOpacity = 0.28
  let opacity = 0.92
  let dashArray: string | undefined

  if (status === 'approved') {
    color = '#059669'
    fillColor = '#10b981'
    fillOpacity = 0.3
  } else if (status === 'edited') {
    color = '#0284c7'
    fillColor = '#0ea5e9'
    fillOpacity = 0.32
  } else if (status === 'rejected') {
    color = '#e11d48'
    fillColor = '#e11d48'
    fillOpacity = 0.1
    opacity = 0.65
    dashArray = '4 4'
  } else if (confidence !== null && confidence >= 0.7) {
    color = '#d97706'
    fillColor = '#f59e0b'
    fillOpacity = 0.28
  } else if (confidence !== null && confidence >= 0.45) {
    color = '#ea580c'
    fillColor = '#f97316'
    fillOpacity = 0.28
  } else {
    color = '#dc2626'
    fillColor = '#ef4444'
    fillOpacity = 0.28
  }

  if (isEditing) {
    return {
      color: '#0ea5e9',
      weight: 3.5,
      opacity: 1,
      fillColor: '#38bdf8',
      fillOpacity: 0.35,
      dashArray: undefined,
    }
  }

  if (isSelected) {
    return {
      color: '#ffffff',
      weight: 3.5,
      opacity: 1,
      fillColor,
      fillOpacity: status === 'rejected' ? 0.22 : 0.44,
      dashArray: status === 'rejected' ? '4 4' : undefined,
    }
  }

  return {
    color,
    weight: 2,
    opacity,
    fillColor,
    fillOpacity,
    dashArray,
  }
}

function buildPopupElement(
  feature: RoofFeature,
  handlers: {
    onApprove: () => void
    onReject: () => void
    onEdit: () => void
    onDelete: () => void
  }
): HTMLDivElement {
  const { area_m2, perimeter_m, confidence, review_status, source } = feature.properties
  const root = document.createElement('div')
  root.className = 'roof-popup'

  const header = document.createElement('div')
  header.className = 'roof-popup-head'

  const statusPill = document.createElement('span')
  statusPill.className = `roof-status-badge status-${review_status}`
  statusPill.textContent = STATUS_LABELS[review_status]
  header.appendChild(statusPill)

  const originPill = document.createElement('span')
  originPill.className = `roof-origin-badge ${source}`
  originPill.textContent = source === 'manual' ? 'Manual' : 'IA'
  header.appendChild(originPill)
  root.appendChild(header)

  const metrics = document.createElement('div')
  metrics.className = 'roof-popup-metrics'

  const rows: Array<[string, string]> = [
    [
      'Confiança',
      source === 'manual' || confidence === null ? 'Manual' : `${Math.round(confidence * 100)}%`,
    ],
    ['Área', `${area_m2.toFixed(1)} m²`],
    ['Perímetro', `${perimeter_m.toFixed(1)} m`],
  ]

  for (const [label, value] of rows) {
    const row = document.createElement('div')
    row.className = 'roof-popup-row'
    const span = document.createElement('span')
    span.textContent = label
    const strong = document.createElement('strong')
    strong.textContent = value
    row.appendChild(span)
    row.appendChild(strong)
    metrics.appendChild(row)
  }
  root.appendChild(metrics)

  const actions = document.createElement('div')
  actions.className = 'roof-popup-actions'

  const approveBtn = document.createElement('button')
  approveBtn.type = 'button'
  approveBtn.className = 'popup-btn approve'
  approveBtn.textContent = 'Aprovar'
  approveBtn.disabled = review_status === 'approved'
  approveBtn.addEventListener('click', e => {
    e.stopPropagation()
    handlers.onApprove()
  })

  const rejectBtn = document.createElement('button')
  rejectBtn.type = 'button'
  rejectBtn.className = 'popup-btn reject'
  rejectBtn.textContent = 'Rejeitar'
  rejectBtn.disabled = review_status === 'rejected'
  rejectBtn.addEventListener('click', e => {
    e.stopPropagation()
    handlers.onReject()
  })

  const editBtn = document.createElement('button')
  editBtn.type = 'button'
  editBtn.className = 'popup-btn edit'
  editBtn.textContent = 'Editar'
  editBtn.addEventListener('click', e => {
    e.stopPropagation()
    handlers.onEdit()
  })

  const deleteBtn = document.createElement('button')
  deleteBtn.type = 'button'
  deleteBtn.className = 'popup-btn delete'
  deleteBtn.textContent = 'Excluir'
  deleteBtn.addEventListener('click', e => {
    e.stopPropagation()
    handlers.onDelete()
  })

  actions.appendChild(approveBtn)
  actions.appendChild(rejectBtn)
  actions.appendChild(editBtn)
  actions.appendChild(deleteBtn)
  root.appendChild(actions)

  return root
}

type RoofEditorLayerProps = {
  roofs: RoofFeature[]
  visible: boolean
  hideRejected: boolean
  selectedRoofId: string | null
  drawMode: boolean
  editingRoofId: string | null
  onSelectRoof: (roofId: string | null) => void
  onStartEditRoof: (roofId: string) => void
  onEditDirtyChange: (dirty: boolean) => void
  onDrawComplete: () => void
  onCreateManualRoof: (geometry: FootprintPolygon) => Promise<void>
  onUpdateRoof: (roofId: string, payload: RoofPolygonUpdatePayload) => Promise<void>
  onDeleteRoof: (roofId: string) => Promise<void>
  getEditedGeometryRef: MutableRefObject<(() => FootprintPolygon | null) | null>
}

export function RoofEditorLayer({
  roofs,
  visible,
  hideRejected,
  selectedRoofId,
  drawMode,
  editingRoofId,
  onSelectRoof,
  onStartEditRoof,
  onEditDirtyChange,
  onDrawComplete,
  onCreateManualRoof,
  onUpdateRoof,
  onDeleteRoof,
  getEditedGeometryRef,
}: RoofEditorLayerProps) {
  const map = useMap()
  const groupRef = useRef<L.FeatureGroup | null>(null)
  const layersByIdRef = useRef<Map<string, L.Polygon>>(new Map())
  const roofsByIdRef = useRef<Map<string, RoofFeature>>(new Map())

  const callbacksRef = useRef({
    onSelectRoof,
    onStartEditRoof,
    onEditDirtyChange,
    onDrawComplete,
    onCreateManualRoof,
    onUpdateRoof,
    onDeleteRoof,
  })

  useEffect(() => {
    callbacksRef.current = {
      onSelectRoof,
      onStartEditRoof,
      onEditDirtyChange,
      onDrawComplete,
      onCreateManualRoof,
      onUpdateRoof,
      onDeleteRoof,
    }
  }, [
    onSelectRoof,
    onStartEditRoof,
    onEditDirtyChange,
    onDrawComplete,
    onCreateManualRoof,
    onUpdateRoof,
    onDeleteRoof,
  ])

  const drawModeRef = useRef(drawMode)
  const selectedRoofIdRef = useRef(selectedRoofId)
  const editingRoofIdRef = useRef(editingRoofId)

  useEffect(() => {
    drawModeRef.current = drawMode
  }, [drawMode])

  useEffect(() => {
    selectedRoofIdRef.current = selectedRoofId
  }, [selectedRoofId])

  useEffect(() => {
    editingRoofIdRef.current = editingRoofId
  }, [editingRoofId])

  // Initialize pane, feature group, and Geoman Portuguese locale
  useEffect(() => {
    let pane = map.getPane('roofs-overlay')
    if (!pane) {
      pane = map.createPane('roofs-overlay')
      pane.style.zIndex = '430'
    }

    try {
      getMapPm(map)?.setLang?.('pt_br')
    } catch {
      // Ignore if locale key is unavailable
    }

    const group = L.featureGroup().addTo(map)
    groupRef.current = group
    const layersMap = layersByIdRef.current

    return () => {
      getMapPm(map)?.disableDraw()
      group.clearLayers()
      map.removeLayer(group)
      groupRef.current = null
      layersMap.clear()
    }
  }, [map])

  // Sync RoofFeature polygons into FeatureGroup
  useEffect(() => {
    const group = groupRef.current
    if (!group) return

    group.clearLayers()
    layersByIdRef.current.clear()
    roofsByIdRef.current.clear()

    if (!visible) return

    const filtered = hideRejected
      ? roofs.filter(f => f.properties.review_status !== 'rejected')
      : roofs

    for (const feature of filtered) {
      const roofId = feature.properties.id
      roofsByIdRef.current.set(roofId, feature)

      const latLngs = polygonToLatLngs(feature.geometry)
      const isSelected = roofId === selectedRoofIdRef.current
      const isEditing = roofId === editingRoofIdRef.current

      const polygon = L.polygon(latLngs, {
        ...getRoofStyle(feature, isSelected, isEditing),
        pane: 'roofs-overlay',
      })

      polygon.on('click', (e: L.LeafletMouseEvent) => {
        if (drawModeRef.current) return
        L.DomEvent.stopPropagation(e)
        callbacksRef.current.onSelectRoof(roofId)
      })

      polygon.bindPopup(
        () =>
          buildPopupElement(feature, {
            onApprove: () => {
              polygon.closePopup()
              void callbacksRef.current.onUpdateRoof(roofId, { review_status: 'approved' })
            },
            onReject: () => {
              polygon.closePopup()
              void callbacksRef.current.onUpdateRoof(roofId, { review_status: 'rejected' })
            },
            onEdit: () => {
              polygon.closePopup()
              callbacksRef.current.onSelectRoof(roofId)
              callbacksRef.current.onStartEditRoof(roofId)
            },
            onDelete: () => {
              const confirmed = window.confirm(
                `Deseja excluir este polígono de telhado (${feature.properties.area_m2.toFixed(1)} m²)?`
              )
              if (!confirmed) return
              polygon.closePopup()
              void callbacksRef.current.onDeleteRoof(roofId)
            },
          }),
        { maxWidth: 260, className: 'georoof-popup' }
      )

      polygon.addTo(group)
      layersByIdRef.current.set(roofId, polygon)
    }
  }, [roofs, visible, hideRejected])

  // Update styles on selection/edit changes without rebuilding layers
  useEffect(() => {
    for (const [roofId, layer] of layersByIdRef.current.entries()) {
      const feature = roofsByIdRef.current.get(roofId)
      if (!feature) continue
      const isSelected = roofId === selectedRoofId
      const isEditing = roofId === editingRoofId
      layer.setStyle(getRoofStyle(feature, isSelected, isEditing))
      if (isSelected || isEditing) {
        layer.bringToFront()
      }
    }
  }, [selectedRoofId, editingRoofId, roofs, visible, hideRejected])

  // Manage vertex editing on the active editingRoofId
  useEffect(() => {
    if (!editingRoofId || !visible) {
      getEditedGeometryRef.current = null
      return
    }

    const layer = layersByIdRef.current.get(editingRoofId)
    if (!layer) {
      getEditedGeometryRef.current = null
      return
    }

    layer.closePopup()
    layer.bringToFront()

    const pmLayer = getLayerPm(layer)
    pmLayer?.enable({
      allowSelfIntersection: false,
      snappable: true,
      snapDistance: 12,
    })

    const markDirty = () => {
      callbacksRef.current.onEditDirtyChange(true)
    }

    layer.on('pm:edit', markDirty)
    layer.on('pm:markerdragend', markDirty)
    layer.on('pm:vertexadded', markDirty)
    layer.on('pm:vertexremoved', markDirty)

    getEditedGeometryRef.current = () => extractPolygonGeometry(layer)

    return () => {
      layer.off('pm:edit', markDirty)
      layer.off('pm:markerdragend', markDirty)
      layer.off('pm:vertexadded', markDirty)
      layer.off('pm:vertexremoved', markDirty)
      pmLayer?.disable()
      getEditedGeometryRef.current = null

      // Restore coordinates from persisted state in case user cancelled edits
      const saved = roofsByIdRef.current.get(editingRoofId)
      if (saved && groupRef.current?.hasLayer(layer)) {
        layer.setLatLngs(polygonToLatLngs(saved.geometry))
      }
    }
  }, [editingRoofId, visible, roofs, hideRejected, getEditedGeometryRef])

  // Manage Geoman polygon draw mode for manual roof creation
  useEffect(() => {
    const pmMap = getMapPm(map)
    if (!pmMap) return

    if (!drawMode) {
      pmMap.disableDraw()
      return
    }

    map.closePopup()

    pmMap.enableDraw('Polygon', {
      snappable: true,
      snapDistance: 12,
      finishOn: 'dblclick',
      allowSelfIntersection: false,
      templineStyle: { color: '#168d68', weight: 2.5 },
      hintlineStyle: { color: '#168d68', dashArray: [5, 5], weight: 2 },
      pathOptions: {
        color: '#168d68',
        fillColor: '#10b981',
        fillOpacity: 0.25,
        weight: 2.5,
      },
    })

    const handleCreate: L.LeafletEventHandlerFn = e => {
      const createdLayer = (e as unknown as { layer?: L.Layer }).layer
      if (createdLayer) {
        map.removeLayer(createdLayer)
      }
      pmMap.disableDraw()
      callbacksRef.current.onDrawComplete()

      if (createdLayer instanceof L.Polygon) {
        const geometry = extractPolygonGeometry(createdLayer)
        if (geometry) {
          void callbacksRef.current.onCreateManualRoof(geometry)
        }
      }
    }

    map.on('pm:create', handleCreate)

    return () => {
      map.off('pm:create', handleCreate)
      pmMap.disableDraw()
    }
  }, [drawMode, map])

  return null
}
