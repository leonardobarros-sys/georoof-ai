import { useEffect, useMemo, useState, type MutableRefObject } from 'react'
import { MapContainer, TileLayer, GeoJSON, Pane, useMap } from 'react-leaflet'
import L, { type LatLngBoundsExpression } from 'leaflet'
import {
  MapPinned,
  Crosshair,
  Crop,
  Eye,
  EyeOff,
  Layers,
  Map as MapIcon,
  Pencil,
  PenTool,
  Pentagon,
  RotateCcw,
  Save,
  Scissors,
  Signpost,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import type {
  AoiCategory,
  AreaOfInterest,
  DetectionRun,
  FootprintPolygon,
  ImageAsset,
  RoofFeature,
  RoofPolygonUpdatePayload,
  TileJSON,
} from '../types'
import { fetchTileJson, getImageTileUrlTemplate } from '../services/api'
import { RoofEditorLayer } from './RoofEditorLayer'
import {
  AoiDrawLayer,
  estimatePolygonAreaM2,
  formatAreaShort,
  type AoiDrawShape,
} from './AoiDrawLayer'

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

function FitAoiBounds({
  aoi,
  focusTrigger,
}: {
  aoi: AreaOfInterest | null
  focusTrigger: number
}) {
  const map = useMap()
  useEffect(() => {
    if (!aoi || focusTrigger <= 0) return
    const layer = L.geoJSON(aoi.geometry_geojson)
    const bounds = layer.getBounds()
    if (bounds.isValid()) {
      map.fitBounds(bounds.pad(0.22), { maxZoom: 20 })
    }
  }, [aoi, focusTrigger, map])
  return null
}

type MapViewProps = {
  selectedImage: ImageAsset | null
  refreshKey?: number
  detections: DetectionRun[]
  selectedRunId: string | null
  onSelectRun: (runId: string) => void
  roofs: RoofFeature[]
  selectedRoofId: string | null
  onSelectRoof: (roofId: string | null) => void
  editingRoofId: string | null
  editDirty: boolean
  savingEdit: boolean
  onStartEditRoof: (roofId: string) => void
  onEditDirtyChange: (dirty: boolean) => void
  onSaveEditRoof: () => Promise<void>
  onCancelEditRoof: () => void
  getEditedGeometryRef: MutableRefObject<(() => FootprintPolygon | null) | null>
  onOpenDetectModal: () => void
  analysisAoi: FootprintPolygon | null
  onChangeAnalysisAoi: (aoi: FootprintPolygon | null) => void
  savedAois: AreaOfInterest[]
  selectedAoiId: string | null
  onSelectAoi: (aoiId: string | null) => void
  onSaveDrawnAoi: (name: string, category: AoiCategory, geometry: FootprintPolygon) => Promise<void>
  externalAoiDrawTrigger?: number
  aoiFocusTrigger?: number
  onCreateManualRoof: (geometry: FootprintPolygon) => Promise<void>
  onUpdateRoof: (roofId: string, payload: RoofPolygonUpdatePayload) => Promise<void>
  onDeleteRoof: (roofId: string) => Promise<void>
}

export function MapView({
  selectedImage,
  refreshKey = 0,
  detections,
  selectedRunId,
  onSelectRun,
  roofs,
  selectedRoofId,
  onSelectRoof,
  editingRoofId,
  editDirty,
  savingEdit,
  onStartEditRoof,
  onEditDirtyChange,
  onSaveEditRoof,
  onCancelEditRoof,
  getEditedGeometryRef,
  onOpenDetectModal,
  analysisAoi,
  onChangeAnalysisAoi,
  savedAois,
  selectedAoiId,
  onSelectAoi,
  onSaveDrawnAoi,
  externalAoiDrawTrigger = 0,
  aoiFocusTrigger = 0,
  onCreateManualRoof,
  onUpdateRoof,
  onDeleteRoof,
}: MapViewProps) {
  const [basemap, setBasemap] = useState<BasemapId>('osm')
  const [showRaster, setShowRaster] = useState(true)
  const [trimCollar, setTrimCollar] = useState(true)
  const [showLabels, setShowLabels] = useState(true)
  const [showFootprint, setShowFootprint] = useState(true)
  const [showRoofs, setShowRoofs] = useState(true)
  const [hideRejected, setHideRejected] = useState(false)
  const [drawMode, setDrawMode] = useState(false)
  const [aoiDrawShape, setAoiDrawShape] = useState<AoiDrawShape>(null)
  const [showSaveAoiForm, setShowSaveAoiForm] = useState(false)
  const [newAoiName, setNewAoiName] = useState('')
  const [newAoiCategory, setNewAoiCategory] = useState<AoiCategory>('bairro')
  const [savingAoi, setSavingAoi] = useState(false)
  const [rasterOpacity, setRasterOpacity] = useState(1)
  const [fitTrigger, setFitTrigger] = useState(0)
  const [tileJson, setTileJson] = useState<TileJSON | null>(null)
  const [tileLoading, setTileLoading] = useState(false)

  const aoiAreaM2 = useMemo(() => estimatePolygonAreaM2(analysisAoi), [analysisAoi])
  const selectedSavedAoi = useMemo(
    () => savedAois.find(item => item.id === selectedAoiId) ?? null,
    [savedAois, selectedAoiId]
  )

  useEffect(() => {
    if (externalAoiDrawTrigger > 0 && selectedImage) {
      setDrawMode(false)
      setAoiDrawShape('polygon')
      setShowSaveAoiForm(true)
    }
  }, [externalAoiDrawTrigger, selectedImage])

  useEffect(() => {
    if (!analysisAoi) {
      setShowSaveAoiForm(false)
    }
  }, [analysisAoi])

  async function handleConfirmSaveAoi(e: React.FormEvent) {
    e.preventDefault()
    if (!analysisAoi || !newAoiName.trim()) return
    setSavingAoi(true)
    try {
      await onSaveDrawnAoi(newAoiName.trim(), newAoiCategory, analysisAoi)
      setNewAoiName('')
      setShowSaveAoiForm(false)
    } finally {
      setSavingAoi(false)
    }
  }

  const completedRuns = useMemo(
    () => detections.filter(run => run.status === 'completed'),
    [detections]
  )
  const activeRun = useMemo(
    () => detections.find(run => run.id === selectedRunId) ?? null,
    [detections, selectedRunId]
  )

  useEffect(() => {
    setDrawMode(false)
    setAoiDrawShape(null)
  }, [selectedImage?.id, selectedRunId, editingRoofId])

  useEffect(() => {
    if (selectedRunId) {
      setShowRoofs(true)
    }
  }, [selectedRunId])

  function handleToggleDrawMode() {
    if (!activeRun) return
    if (editingRoofId) {
      onCancelEditRoof()
    }
    setAoiDrawShape(null)
    setShowRoofs(true)
    setDrawMode(prev => !prev)
  }

  function handleToggleAoiDraw(shape: 'rectangle' | 'polygon') {
    if (!selectedImage) return
    if (editingRoofId) {
      onCancelEditRoof()
    }
    setDrawMode(false)
    setAoiDrawShape(prev => (prev === shape ? null : shape))
  }

  function handleStartEdit(roofId: string) {
    setDrawMode(false)
    setAoiDrawShape(null)
    setShowRoofs(true)
    onStartEditRoof(roofId)
  }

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

      {selectedImage && (
        <div
          className="map-roof-controls"
          role="toolbar"
          aria-label="Controles de detecção e edição de telhados"
        >
          <button
            type="button"
            className="primary-btn small-btn"
            onClick={onOpenDetectModal}
            title={
              analysisAoi
                ? 'Executar detecção de telhados apenas dentro da área recortada'
                : 'Configurar e executar detecção automática de telhados por IA'
            }
          >
            <Sparkles size={13} /> {analysisAoi ? 'Detectar na área' : 'Detectar telhados'}
          </button>

          <button
            type="button"
            className={`toggle-pill ${aoiDrawShape === 'rectangle' ? 'active-aoi' : ''}`}
            onClick={() => handleToggleAoiDraw('rectangle')}
            title="Recortar um retângulo no mapa para limitar onde a IA vai analisar"
          >
            <Crop size={13} /> {aoiDrawShape === 'rectangle' ? 'Cancelar recorte' : 'Recortar área'}
          </button>

          <button
            type="button"
            className={`toggle-pill ${aoiDrawShape === 'polygon' ? 'active-aoi' : ''}`}
            onClick={() => handleToggleAoiDraw('polygon')}
            title="Desenhar um polígono livre para limitar onde a IA vai analisar"
          >
            <Pentagon size={13} />{' '}
            {aoiDrawShape === 'polygon' ? 'Cancelar polígono' : 'Polígono AOI'}
          </button>

          {analysisAoi && (
            <span className="aoi-active-chip">
              <span>Área: {formatAreaShort(aoiAreaM2)}</span>
              <button
                type="button"
                className="aoi-save-chip-btn"
                onClick={() => setShowSaveAoiForm(v => !v)}
                title="Salvar este recorte como Área de Interesse (AOI) do projeto"
              >
                <Save size={11} /> Salvar AOI
              </button>
              <button
                type="button"
                className="aoi-clear-btn"
                onClick={() => onChangeAnalysisAoi(null)}
                title="Remover recorte de área (voltar para imagem inteira)"
                aria-label="Limpar área recortada"
              >
                <Trash2 size={11} />
              </button>
            </span>
          )}

          {savedAois.length > 0 && (
            <select
              className="run-select aoi-filter-select"
              aria-label="Filtrar telhados por Área de Interesse (AOI)"
              value={selectedAoiId ?? ''}
              onChange={e => onSelectAoi(e.target.value || null)}
            >
              <option value="">AOI: Imagem inteira</option>
              {savedAois.map(item => (
                <option key={item.id} value={item.id}>
                  AOI: {item.name} ({formatAreaShort(item.area_m2)})
                </option>
              ))}
            </select>
          )}

          <button
            type="button"
            className={`toggle-pill ${showRoofs && activeRun ? 'active' : ''}`}
            disabled={!activeRun}
            onClick={() => setShowRoofs(v => !v)}
            title="Mostrar ou ocultar camada vetorial de telhados"
          >
            {showRoofs ? <Eye size={13} /> : <EyeOff size={13} />} Telhados
            {activeRun ? ` (${roofs.length})` : ''}
          </button>

          {completedRuns.length > 1 && (
            <select
              className="run-select"
              aria-label="Selecionar execução de detecção"
              value={selectedRunId ?? ''}
              onChange={e => onSelectRun(e.target.value)}
            >
              {completedRuns.map(run => {
                const profileLabel =
                  typeof run.params?.analysis_profile_label === 'string'
                    ? run.params.analysis_profile_label
                    : null
                return (
                  <option key={run.id} value={run.id}>
                    {new Date(run.created_at).toLocaleTimeString('pt-BR', {
                      hour: '2-digit',
                      minute: '2-digit',
                    })}
                    {profileLabel ? ` · ${profileLabel}` : ''} · {run.total_roofs} telhados ·{' '}
                    {run.model_name}
                  </option>
                )
              })}
            </select>
          )}

          <button
            type="button"
            className={`toggle-pill ${hideRejected ? 'active' : ''}`}
            disabled={!activeRun || !showRoofs}
            onClick={() => setHideRejected(v => !v)}
            title="Ocultar telhados marcados como rejeitados"
          >
            Ocultar rejeitados
          </button>

          {activeRun && (
            <button
              type="button"
              className={`toggle-pill ${drawMode ? 'active-draw' : ''}`}
              onClick={handleToggleDrawMode}
              title="Desenhar manualmente um novo polígono de telhado no mapa"
            >
              {drawMode ? <X size={13} /> : <PenTool size={13} />}
              {drawMode ? 'Cancelar desenho' : 'Desenhar telhado'}
            </button>
          )}

          {activeRun && selectedRoofId && !editingRoofId && showRoofs && (
            <button
              type="button"
              className="secondary-btn small-btn"
              onClick={() => handleStartEdit(selectedRoofId)}
              title="Editar os vértices do telhado selecionado"
            >
              <Pencil size={13} /> Editar vértices
            </button>
          )}
        </div>
      )}

      {analysisAoi && showSaveAoiForm && (
        <form className="map-mode-banner aoi-save-banner" onSubmit={e => void handleConfirmSaveAoi(e)}>
          <span>
            <Save size={13} /> Salvar recorte como AOI persistida ({formatAreaShort(aoiAreaM2)}):
          </span>
          <div className="aoi-save-inputs">
            <input
              type="text"
              placeholder="Ex.: Centro Histórico, Quadra 12"
              value={newAoiName}
              onChange={e => setNewAoiName(e.target.value)}
              required
            />
            <select
              value={newAoiCategory}
              onChange={e => setNewAoiCategory(e.target.value as AoiCategory)}
              aria-label="Categoria da AOI"
            >
              <option value="bairro">Bairro</option>
              <option value="quadra">Quadra</option>
              <option value="lote">Lote</option>
              <option value="setor_censitario">Setor Censitário</option>
              <option value="custom">Personalizada</option>
            </select>
            <button type="submit" className="primary-btn small-btn" disabled={savingAoi || !newAoiName.trim()}>
              {savingAoi ? 'Salvando...' : 'Salvar AOI'}
            </button>
            <button
              type="button"
              className="secondary-btn small-btn"
              onClick={() => setShowSaveAoiForm(false)}
            >
              Cancelar
            </button>
          </div>
        </form>
      )}

      {aoiDrawShape && (
        <div className="map-mode-banner aoi" role="status">
          <span>
            <Crop size={13} />{' '}
            {aoiDrawShape === 'rectangle'
              ? 'Recorte de área (retângulo): clique em um canto e depois no canto oposto da quadra/região para analisar.'
              : 'Recorte de área (polígono): clique para marcar os vértices da região de análise e dê duplo clique para finalizar.'}
          </span>
          <button
            type="button"
            className="secondary-btn small-btn"
            onClick={() => setAoiDrawShape(null)}
          >
            <X size={13} /> Cancelar
          </button>
        </div>
      )}

      {drawMode && (
        <div className="map-mode-banner draw" role="status">
          <span>
            <PenTool size={13} /> Modo desenho ativo: clique no mapa para marcar os vértices do
            telhado e dê duplo clique para finalizar.
          </span>
          <button
            type="button"
            className="secondary-btn small-btn"
            onClick={() => setDrawMode(false)}
          >
            <X size={13} /> Cancelar
          </button>
        </div>
      )}

      {editingRoofId && (
        <div className="map-mode-banner edit" role="status">
          <span>
            <Pencil size={13} />{' '}
            {editDirty
              ? 'Vértices alterados — salve para recalcular área e perímetro no PostGIS.'
              : 'Modo edição de vértices ativo: arraste os pontos do polígono selecionado no mapa.'}
          </span>
          <div className="map-mode-actions">
            <button
              type="button"
              className="primary-btn small-btn"
              disabled={savingEdit}
              onClick={() => void onSaveEditRoof()}
            >
              <Save size={13} /> {savingEdit ? 'Salvando...' : 'Salvar contorno'}
            </button>
            <button
              type="button"
              className="secondary-btn small-btn"
              disabled={savingEdit}
              onClick={onCancelEditRoof}
            >
              <RotateCcw size={13} /> Cancelar edição
            </button>
          </div>
        </div>
      )}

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

          {selectedImage && (
            <AoiDrawLayer
              aoi={analysisAoi}
              savedAois={savedAois}
              selectedSavedAoiId={selectedAoiId}
              onSelectSavedAoi={onSelectAoi}
              drawShape={aoiDrawShape}
              onAoiCreated={geometry => {
                setAoiDrawShape(null)
                onChangeAnalysisAoi(geometry)
              }}
              onDrawCancelled={() => setAoiDrawShape(null)}
            />
          )}

          {selectedImage && activeRun && (
            <RoofEditorLayer
              roofs={roofs}
              visible={showRoofs}
              hideRejected={hideRejected}
              selectedRoofId={selectedRoofId}
              drawMode={drawMode}
              editingRoofId={editingRoofId}
              onSelectRoof={onSelectRoof}
              onStartEditRoof={handleStartEdit}
              onEditDirtyChange={onEditDirtyChange}
              onDrawComplete={() => setDrawMode(false)}
              onCreateManualRoof={onCreateManualRoof}
              onUpdateRoof={onUpdateRoof}
              onDeleteRoof={onDeleteRoof}
              getEditedGeometryRef={getEditedGeometryRef}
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
          <FitAoiBounds aoi={selectedSavedAoi} focusTrigger={aoiFocusTrigger} />
        </MapContainer>

        {!selectedImage && (
          <div className="map-empty">
            <MapPinned size={30} />
            <strong>Nenhuma imagem selecionada</strong>
            <span>Importe um GeoTIFF para visualizar a imagem e sua extensão no mapa.</span>
          </div>
        )}
      </div>

      {selectedImage && activeRun && showRoofs && roofs.length > 0 && (
        <div className="map-legend" aria-label="Legenda dos polígonos de telhados">
          <span className="legend-item">
            <i className="swatch approved" /> Aprovado
          </span>
          <span className="legend-item">
            <i className="swatch edited" /> Editado
          </span>
          <span className="legend-item">
            <i className="swatch ai-high" /> IA Alta conf.
          </span>
          <span className="legend-item">
            <i className="swatch ai-mid" /> IA Média/Baixa
          </span>
          <span className="legend-item">
            <i className="swatch rejected" /> Rejeitado
          </span>
        </div>
      )}
    </div>
  )
}
