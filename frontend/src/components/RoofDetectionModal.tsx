import { useEffect, useState } from 'react'
import { AlertCircle, AlertTriangle, CheckCircle2, SlidersHorizontal, Sparkles, X } from 'lucide-react'
import type { DetectionRunParams, ImageAsset } from '../types'

type RoofDetectionModalProps = {
  open: boolean
  image: ImageAsset | null
  onClose: () => void
  onStartDetection: (params: DetectionRunParams) => Promise<void>
}

type ResolutionTier = 'ideal' | 'moderate' | 'coarse' | 'unknown'

function getResolutionTier(gsd: number | null): ResolutionTier {
  if (gsd === null || !Number.isFinite(gsd)) return 'unknown'
  if (gsd <= 0.3) return 'ideal'
  if (gsd <= 1.0) return 'moderate'
  return 'coarse'
}

export function RoofDetectionModal({
  open,
  image,
  onClose,
  onStartDetection,
}: RoofDetectionModalProps) {
  const [confidence, setConfidence] = useState(0.35)
  const [minAreaM2, setMinAreaM2] = useState(4)
  const [forceLowResolution, setForceLowResolution] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [localError, setLocalError] = useState('')

  useEffect(() => {
    if (!open) return
    setConfidence(0.35)
    setMinAreaM2(4)
    setForceLowResolution(false)
    setSubmitting(false)
    setLocalError('')
  }, [open, image?.id])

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

  const gsd = image.resolution_meters_approx
  const tier = getResolutionTier(gsd)
  const isBlockedByResolution = tier === 'coarse' && !forceLowResolution

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (isBlockedByResolution) return

    const clampedConf = Math.min(0.9, Math.max(0.1, Number(confidence)))
    const clampedArea = Math.min(500, Math.max(1, Number(minAreaM2)))

    if (!Number.isFinite(clampedConf) || !Number.isFinite(clampedArea)) {
      setLocalError('Informe valores numéricos válidos para confiança e área mínima.')
      return
    }

    setSubmitting(true)
    setLocalError('')
    try {
      await onStartDetection({
        confidence_threshold: Number(clampedConf.toFixed(2)),
        min_area_m2: clampedArea,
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
              <p>Configure os parâmetros da inferência geoespacial</p>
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
          </div>

          <div className="modal-section-label">
            <SlidersHorizontal size={12} /> PARÂMETROS DE DETECÇÃO
          </div>

          <div className="modal-field">
            <div className="modal-field-head">
              <label htmlFor="roof-confidence-range">Confiança mínima</label>
              <span className="modal-value-pill">{Math.round(confidence * 100)}%</span>
            </div>
            <input
              id="roof-confidence-range"
              type="range"
              min={0.1}
              max={0.9}
              step={0.05}
              value={confidence}
              disabled={submitting}
              onChange={e => setConfidence(Number(e.target.value))}
            />
            <div className="range-scale">
              <span>10% (mais sensível)</span>
              <span>35% padrão</span>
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
              {submitting ? 'Enfileirando...' : 'Iniciar detecção'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
