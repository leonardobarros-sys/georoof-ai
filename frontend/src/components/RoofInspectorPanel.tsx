import { useState } from 'react'
import { Ban, Check, Pencil, RotateCcw, Save, Sparkles, Trash2 } from 'lucide-react'
import type { DetectionRun, ReviewStatus, RoofFeature, RoofPolygonUpdatePayload } from '../types'

const REVIEW_STATUS_META: Record<ReviewStatus, { label: string; className: string }> = {
  unreviewed: { label: 'Não revisado', className: 'status-unreviewed' },
  approved: { label: 'Aprovado', className: 'status-approved' },
  rejected: { label: 'Rejeitado', className: 'status-rejected' },
  edited: { label: 'Editado', className: 'status-edited' },
}

type RoofInspectorPanelProps = {
  activeRun: DetectionRun | null
  selectedRoof: RoofFeature | null
  isEditingGeometry: boolean
  editDirty: boolean
  savingEdit: boolean
  onStartEditGeometry: (roofId: string) => void
  onSaveEditGeometry: () => Promise<void>
  onCancelEditGeometry: () => void
  onUpdateRoof: (roofId: string, payload: RoofPolygonUpdatePayload) => Promise<void>
  onDeleteRoof: (roofId: string) => Promise<void>
  onClearSelection: () => void
}

export function RoofInspectorPanel({
  activeRun,
  selectedRoof,
  isEditingGeometry,
  editDirty,
  savingEdit,
  onStartEditGeometry,
  onSaveEditGeometry,
  onCancelEditGeometry,
  onUpdateRoof,
  onDeleteRoof,
  onClearSelection,
}: RoofInspectorPanelProps) {
  const [busyAction, setBusyAction] = useState<'approve' | 'reject' | 'delete' | null>(null)

  if (!activeRun && !selectedRoof) return null

  async function handleReviewStatus(status: ReviewStatus) {
    if (!selectedRoof) return
    setBusyAction(status === 'approved' ? 'approve' : 'reject')
    try {
      await onUpdateRoof(selectedRoof.properties.id, { review_status: status })
    } finally {
      setBusyAction(null)
    }
  }

  async function handleDelete() {
    if (!selectedRoof) return
    const confirmed = window.confirm(
      `Deseja excluir este polígono de telhado (${selectedRoof.properties.area_m2.toFixed(1)} m²)?`
    )
    if (!confirmed) return
    setBusyAction('delete')
    try {
      await onDeleteRoof(selectedRoof.properties.id)
    } finally {
      setBusyAction(null)
    }
  }

  const props = selectedRoof?.properties
  const statusMeta = props ? REVIEW_STATUS_META[props.review_status] : null

  return (
    <div className="panel roof-inspector-panel">
      <div className="panel-heading">
        <div>
          <h2>Inspeção de telhados</h2>
          <p>
            {activeRun
              ? `${activeRun.model_name} · ${new Date(activeRun.created_at).toLocaleDateString('pt-BR')}`
              : 'Revisão e edição vetorial'}
          </p>
        </div>
        {activeRun && (
          <span className="tag">
            <Sparkles size={10} /> {activeRun.total_roofs} telhado(s)
          </span>
        )}
      </div>

      {activeRun && (
        <div className="run-summary-strip">
          <div className="run-stat">
            <span>Área total</span>
            <strong>{activeRun.total_area_m2.toFixed(1)} m²</strong>
          </div>
          <div className="run-stat">
            <span>Aprovados</span>
            <strong className="ok">{activeRun.approved_count}</strong>
          </div>
          <div className="run-stat">
            <span>Editados</span>
            <strong className="info">{activeRun.edited_count}</strong>
          </div>
          <div className="run-stat">
            <span>Rejeitados</span>
            <strong className="danger">{activeRun.rejected_count}</strong>
          </div>
        </div>
      )}

      {selectedRoof && props && statusMeta ? (
        <div className="roof-inspector-body">
          <div className="roof-badge-row">
            <div className="roof-badges">
              <span className={`roof-status-badge ${statusMeta.className}`}>
                {statusMeta.label}
              </span>
              <span className={`roof-origin-badge ${props.source}`}>
                {props.source === 'manual' ? 'Manual' : 'IA'}
              </span>
            </div>
            <button
              type="button"
              className="link-reset-btn"
              onClick={onClearSelection}
              disabled={isEditingGeometry}
            >
              Limpar seleção
            </button>
          </div>

          <div className="meta-row">
            <span>Confiança</span>
            <strong>
              {props.source === 'manual' || props.confidence === null
                ? 'Manual'
                : `${Math.round(props.confidence * 100)}%`}
            </strong>
          </div>
          <div className="meta-row">
            <span>Área estimada</span>
            <strong>{props.area_m2.toFixed(1)} m²</strong>
          </div>
          <div className="meta-row">
            <span>Perímetro</span>
            <strong>{props.perimeter_m.toFixed(1)} m</strong>
          </div>

          {isEditingGeometry ? (
            <div className="roof-edit-callout">
              <p>
                {editDirty
                  ? 'Alterações no contorno prontas para salvar.'
                  : 'Arraste os vértices do polígono diretamente no mapa.'}
              </p>
              <div className="roof-action-grid">
                <button
                  type="button"
                  className="primary-btn small-btn"
                  disabled={savingEdit}
                  onClick={() => void onSaveEditGeometry()}
                >
                  <Save size={13} /> {savingEdit ? 'Salvando...' : 'Salvar contorno'}
                </button>
                <button
                  type="button"
                  className="secondary-btn small-btn"
                  disabled={savingEdit}
                  onClick={onCancelEditGeometry}
                >
                  <RotateCcw size={13} /> Cancelar
                </button>
              </div>
            </div>
          ) : (
            <div className="roof-action-grid">
              <button
                type="button"
                className={`roof-approve-btn small-btn ${
                  props.review_status === 'approved' ? 'active' : ''
                }`}
                disabled={busyAction !== null || props.review_status === 'approved'}
                onClick={() => void handleReviewStatus('approved')}
              >
                <Check size={13} />
                {busyAction === 'approve' ? 'Aprovando...' : 'Aprovar'}
              </button>
              <button
                type="button"
                className={`roof-reject-btn small-btn ${
                  props.review_status === 'rejected' ? 'active' : ''
                }`}
                disabled={busyAction !== null || props.review_status === 'rejected'}
                onClick={() => void handleReviewStatus('rejected')}
              >
                <Ban size={13} />
                {busyAction === 'reject' ? 'Rejeitando...' : 'Rejeitar'}
              </button>
              <button
                type="button"
                className="secondary-btn small-btn"
                disabled={busyAction !== null}
                onClick={() => onStartEditGeometry(props.id)}
              >
                <Pencil size={13} /> Editar contorno
              </button>
              <button
                type="button"
                className="danger-btn small-btn"
                disabled={busyAction !== null}
                onClick={() => void handleDelete()}
              >
                <Trash2 size={13} /> {busyAction === 'delete' ? 'Excluindo...' : 'Excluir'}
              </button>
            </div>
          )}
        </div>
      ) : (
        <div className="roof-inspector-hint">
          Clique em um telhado no mapa para inspecionar métricas, aprovar, rejeitar ou editar seus
          vértices.
        </div>
      )}
    </div>
  )
}
