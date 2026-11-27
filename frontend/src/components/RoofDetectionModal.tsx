import { useEffect, useState } from 'react'
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Crop,
  Gauge,
  SlidersHorizontal,
  Sparkles,
  Trees,
  Square,
  X,
} from 'lucide-react'
import type { AnalysisProfile, DetectionRunParams, FootprintPolygon, ImageAsset } from '../types'
import { estimatePolygonAreaM2, formatAreaShort } from './AoiDrawLayer'

type RoofDetectionModalProps = {
  open: boolean
  image: ImageAsset | null
  analysisAoi: FootprintPolygon | null
  onClose: () => void
  onStartDetection: (params: DetectionRunParams) => Promise<void>
}

type ResolutionTier = 'ideal' | 'moderate' | 'coarse' | 'unknown'

type ProfileOption = {
  id: AnalysisProfile
  index: number
  label: string
  shortHint: string
  reliabilityPct: number
  defaultConfidence: number
  engineSummary: string
  etaCpu: string
  etaGpu: string
}

const PROFILE_OPTIONS: ProfileOption[] = [
  {
    id: 'fast',
    index: 0,
    label: 'Rápido',
    shortHint: 'Triagem ágil',
    reliabilityPct: 40,
    defaultConfidence: 0.4,
    engineSummary: 'YOLOv8s · GSD 0,22 m/px · 1 passada',
    etaCpu: '~35–45s em CPU',
    etaGpu: '~2s em GPU',
  },
  {
    id: 'balanced',
    index: 1,
    label: 'Balanceado',
    shortHint: 'Recomendado',
    reliabilityPct: 35,
    defaultConfidence: 0.35,
    engineSummary: 'YOLOv8m · GSD 0,16 m/px · maior detalhamento',
    etaCpu: '~65–95s em CPU',
    etaGpu: '~4s em GPU',
  },
  {
    id: 'high_precision',
    index: 2,
    label: 'Alta Precisão',
    shortHint: 'Máxima fidelidade',
    reliabilityPct: 28,
    defaultConfidence: 0.28,
    engineSummary: 'YOLOv8m · Multi-escala (0,12 + 0,22 m/px) + refinamento MobileSAM',
    etaCpu: '~2–3 min em CPU',
    etaGpu: '~8–10s em GPU',
  },
]

function getResolutionTier(gsd: number | null): ResolutionTier {
  if (gsd === null || !Number.isFinite(gsd)) return 'unknown'
  if (gsd <= 0.3) return 'ideal'
  if (gsd <= 1.0) return 'moderate'
  return 'coarse'
}

export function RoofDetectionModal({
  open,
  image,
  analysisAoi,
  onClose,
  onStartDetection,
}: RoofDetectionModalProps) {
  const [profileIndex, setProfileIndex] = useState(1)
  const [useAoi, setUseAoi] = useState(true)
  const [filterVegetation, setFilterVegetation] = useState(true)
  const [regularizePolygons, setRegularizePolygons] = useState(true)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [customConfidence, setCustomConfidence] = useState<number | null>(null)
  const [minAreaM2, setMinAreaM2] = useState(4)
  const [forceLowResolution, setForceLowResolution] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [localError, setLocalError] = useState('')

  useEffect(() => {
    if (!open) return
    setProfileIndex(1)
    setUseAoi(Boolean(analysisAoi))
    setFilterVegetation(true)
    setRegularizePolygons(true)
    setShowAdvanced(false)
    setCustomConfidence(null)
    setMinAreaM2(4)
    setForceLowResolution(false)
    setSubmitting(false)
    setLocalError('')
  }, [open, image?.id, analysisAoi])

  useEffect(() => {
    if (!open) return
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape' && !submitting) {
        onClose()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [open, submitting, onClose])

  if (!open || !image) return null

  const activeProfile = PROFILE_OPTIONS[profileIndex] ?? PROFILE_OPTIONS[1]
  const effectiveConfidence = customConfidence ?? activeProfile.defaultConfidence
  const gsd = image.resolution_meters_approx
  const tier = getResolutionTier(gsd)
  const isBlockedByResolution = tier === 'coarse' && !forceLowResolution

  function handleSelectProfile(idx: number) {
    setProfileIndex(idx)
    setCustomConfidence(null)
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (isBlockedByResolution) return

    const clampedConf = Math.min(0.9, Math.max(0.1, Number(effectiveConfidence)))
    const clampedArea = Math.min(500, Math.max(1, Number(minAreaM2)))

    if (!Number.isFinite(clampedConf) || !Number.isFinite(clampedArea)) {
      setLocalError('Informe valores numéricos válidos para confiança e área mínima.')
      return
    }

    setSubmitting(true)
    setLocalError('')
    try {
      await onStartDetection({
        analysis_profile: activeProfile.id,
        confidence_threshold: Number(clampedConf.toFixed(2)),
        min_area_m2: clampedArea,
        filter_vegetation: filterVegetation,
        regularize_polygons: regularizePolygons,
        aoi_geojson: analysisAoi && useAoi ? analysisAoi : null,
        force_low_resolution: tier === 'coarse' ? forceLowResolution : false,
      })
      onClose()
    } catch (err: unknown) {
      setLocalError(
        err instanceof Error ? err.message : 'Não foi possível iniciar a detecção de telhados.'
      )
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={e => {
        if (e.target === e.currentTarget && !submitting) onClose()
      }}
    >
      <div
        className="modal-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="roof-detection-modal-title"
      >
        <div className="modal-header">
          <div className="modal-title-group">
            <div className="modal-icon">
              <Sparkles size={18} />
            </div>
            <div>
              <h2 id="roof-detection-modal-title">Detectar telhados (IA)</h2>
              <p>Equilibre velocidade e precisão da análise geoespacial</p>
            </div>
          </div>
          <button
            type="button"
            className="modal-close-btn"
            onClick={onClose}
            disabled={submitting}
            aria-label="Fechar janela"
          >
            <X size={16} />
          </button>
        </div>

        <form className="modal-body" onSubmit={handleSubmit}>
          <div className="modal-image-card">
            <div className="modal-image-row">
              <span>Imagem selecionada</span>
              <strong>{image.original_filename}</strong>
            </div>
            <div className="modal-image-row">
              <span>Resolução métrica aprox. (GSD)</span>
              <strong>{gsd !== null ? `${gsd.toFixed(3)} m/px` : 'Não estimada'}</strong>
            </div>

            {tier === 'ideal' && (
              <div className="resolution-badge ideal">
                <CheckCircle2 size={15} />
                <span>Resolução ideal para telhados (≤ 0,30 m/px)</span>
              </div>
            )}

            {tier === 'moderate' && (
              <div className="resolution-badge moderate">
                <AlertTriangle size={15} />
                <span>Resolução moderada — precisão pode ser reduzida</span>
              </div>
            )}

            {tier === 'coarse' && (
              <div className="resolution-badge coarse">
                <AlertCircle size={15} />
                <div>
                  <strong>
                    Resolução grosseira (&gt; 1,0 m/px) — incompatível para detecção precisa de
                    telhados
                  </strong>
                  <label className="force-checkbox">
                    <input
                      type="checkbox"
                      checked={forceLowResolution}
                      onChange={e => setForceLowResolution(e.target.checked)}
                      disabled={submitting}
                    />
                    <span>Forçar execução mesmo assim (teste)</span>
                  </label>
                </div>
              </div>
            )}

            {tier === 'unknown' && (
              <div className="resolution-badge moderate">
                <AlertTriangle size={15} />
                <span>Resolução métrica não disponível nos metadados — será validada no servidor</span>
              </div>
            )}

            {analysisAoi && (
              <label className="aoi-modal-banner">
                <input
                  type="checkbox"
                  checked={useAoi}
                  onChange={e => setUseAoi(e.target.checked)}
                  disabled={submitting}
                />
                <Crop size={14} />
                <div>
                  <strong>
                    Área recortada selecionada ({formatAreaShort(estimatePolygonAreaM2(analysisAoi))})
                  </strong>
                  <span>
                    {useAoi
                      ? 'A IA vai processar somente a região recortada no mapa (muito mais rápido).'
                      : 'Desmarcado: a IA vai analisar a imagem inteira.'}
                  </span>
                </div>
              </label>
            )}
          </div>

          <div className="modal-section-label">
            <Gauge size={12} /> VELOCIDADE ↔ PRECISÃO DA ANÁLISE
          </div>

          <div className="modal-field">
            <div className="modal-field-head">
              <label htmlFor="roof-profile-range">Perfil de análise</label>
              <span className="modal-value-pill">
                {activeProfile.label} · conf. {Math.round(effectiveConfidence * 100)}%
              </span>
            </div>

            <input
              id="roof-profile-range"
              type="range"
              min={0}
              max={2}
              step={1}
              value={profileIndex}
              disabled={submitting}
              onChange={e => handleSelectProfile(Number(e.target.value))}
            />

            <div className="profile-cards" role="radiogroup" aria-label="Perfis de análise">
              {PROFILE_OPTIONS.map(opt => (
                <button
                  key={opt.id}
                  type="button"
                  role="radio"
                  aria-checked={profileIndex === opt.index}
                  className={`profile-card ${profileIndex === opt.index ? 'active' : ''}`}
                  disabled={submitting}
                  onClick={() => handleSelectProfile(opt.index)}
                >
                  <strong>{opt.label}</strong>
                  <span>{opt.shortHint}</span>
                </button>
              ))}
            </div>

            <div className="profile-details-box">
              <div>
                <strong>Motor:</strong> {activeProfile.engineSummary}
              </div>
              <div className="profile-eta-row">
                <span>Estimativa: {activeProfile.etaCpu}</span>
                <span>({activeProfile.etaGpu})</span>
              </div>
            </div>
          </div>

          <div className="modal-toggles">
            <label className="modal-toggle-item">
              <input
                type="checkbox"
                checked={filterVegetation}
                onChange={e => setFilterVegetation(e.target.checked)}
                disabled={submitting}
              />
              <div>
                <strong>
                  <Trees size={13} /> Filtrar vegetação (ExG)
                </strong>
                <span>Descarta falsos positivos sobre copas de árvores e áreas verdes.</span>
              </div>
            </label>

            <label className="modal-toggle-item">
              <input
                type="checkbox"
                checked={regularizePolygons}
                onChange={e => setRegularizePolygons(e.target.checked)}
                disabled={submitting}
              />
              <div>
                <strong>
                  <Square size={13} /> Regularizar contornos (90°)
                </strong>
                <span>Alinha arestas dos telhados a ângulos retos com guarda de fidelidade.</span>
              </div>
            </label>
          </div>

          <button
            type="button"
            className="advanced-toggle-btn"
            onClick={() => setShowAdvanced(v => !v)}
            disabled={submitting}
          >
            <SlidersHorizontal size={12} />
            <span>Ajustes avançados (área mínima e confiança)</span>
            {showAdvanced ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>

          {showAdvanced && (
            <div className="advanced-panel">
              <div className="modal-field">
                <div className="modal-field-head">
                  <label htmlFor="roof-confidence-range">Limiar de confiança manual</label>
                  <span className="modal-value-pill">{Math.round(effectiveConfidence * 100)}%</span>
                </div>
                <input
                  id="roof-confidence-range"
                  type="range"
                  min={0.1}
                  max={0.9}
                  step={0.05}
                  value={effectiveConfidence}
                  disabled={submitting}
                  onChange={e => setCustomConfidence(Number(e.target.value))}
                />
                <div className="range-scale">
                  <span>10% (mais sensível)</span>
                  <span>Padrão do perfil ({activeProfile.reliabilityPct}%)</span>
                  <span>90% (mais restritivo)</span>
                </div>
              </div>

              <div className="modal-field">
                <label htmlFor="roof-min-area-input">Área mínima do telhado (m²)</label>
                <input
                  id="roof-min-area-input"
                  type="number"
                  min={1}
                  max={500}
                  step={1}
                  value={minAreaM2}
                  disabled={submitting}
                  onChange={e => setMinAreaM2(Number(e.target.value))}
                />
                <small className="field-hint">
                  Polígonos menores que este limite serão filtrados automaticamente (1 a 500 m²).
                </small>
              </div>
            </div>
          )}

          {localError && (
            <div className="notice error modal-error">
              <AlertCircle size={15} />
              <span>{localError}</span>
            </div>
          )}

          <div className="modal-footer">
            <button
              type="button"
              className="secondary-btn"
              onClick={onClose}
              disabled={submitting}
            >
              Cancelar
            </button>
            <button
              type="submit"
              className="primary-btn"
              disabled={submitting || isBlockedByResolution}
            >
              <Sparkles size={15} />
              {submitting ? 'Enfileirando...' : `Iniciar (${activeProfile.label})`}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
