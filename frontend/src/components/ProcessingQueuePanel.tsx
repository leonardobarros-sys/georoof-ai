import { useState } from 'react'
import {
  Activity,
  CheckCircle2,
  Clock,
  RefreshCw,
  XCircle,
  Ban,
  ChevronDown,
  ChevronUp,
} from 'lucide-react'
import type { JobStatus, ProcessingJob } from '../types'

const JOB_TYPE_LABELS: Record<string, string> = {
  cog_generation: 'Preparação COG e Overviews',
  roof_detection: 'Detecção de Telhados (IA)',
  change_detection: 'Detecção de Mudanças',
  export: 'Exportação Geoespacial',
}

const STATUS_META: Record<JobStatus, { label: string; className: string }> = {
  queued: { label: 'Na fila', className: 'job-queued' },
  running: { label: 'Processando', className: 'job-running' },
  completed: { label: 'Concluído', className: 'job-completed' },
  failed: { label: 'Falhou', className: 'job-failed' },
  cancelled: { label: 'Cancelado', className: 'job-cancelled' },
}

function formatDuration(startedAt: string | null, finishedAt: string | null): string | null {
  if (!startedAt) return null
  const start = new Date(startedAt).getTime()
  const end = finishedAt ? new Date(finishedAt).getTime() : Date.now()
  const seconds = Math.max(0, Math.round((end - start) / 1000))
  if (seconds < 60) return `${seconds}s`
  const mins = Math.floor(seconds / 60)
  const rem = seconds % 60
  return `${mins}m ${rem}s`
}

type ProcessingQueuePanelProps = {
  jobs: ProcessingJob[]
  onRefresh: () => void
  onCancelJob: (jobId: string) => Promise<void>
}

export function ProcessingQueuePanel({
  jobs,
  onRefresh,
  onCancelJob,
}: ProcessingQueuePanelProps) {
  const [expanded, setExpanded] = useState(true)
  const [cancellingId, setCancellingId] = useState<string | null>(null)

  const activeJobs = jobs.filter(j => j.status === 'queued' || j.status === 'running')
  const visibleJobs = expanded ? jobs.slice(0, 8) : activeJobs

  if (!jobs.length) return null

  async function handleCancel(jobId: string) {
    setCancellingId(jobId)
    try {
      await onCancelJob(jobId)
    } finally {
      setCancellingId(null)
    }
  }

  return (
    <section className="panel queue-panel" aria-label="Fila de Processamento">
      <div className="panel-heading queue-heading">
        <div className="queue-title-group">
          <div className={`queue-icon ${activeJobs.length ? 'busy' : ''}`}>
            <Activity size={16} />
          </div>
          <div>
            <h2>Fila de Processamento</h2>
            <p>
              {activeJobs.length
                ? `${activeJobs.length} tarefa(s) em andamento em segundo plano`
                : `Nenhuma tarefa ativa · ${jobs.length} registro(s) recente(s)`}
            </p>
          </div>
        </div>

        <div className="queue-header-actions">
          {activeJobs.length > 0 && (
            <span className="tag queue-active-tag">
              <RefreshCw size={11} className="spin" /> {activeJobs.length} ativo(s)
            </span>
          )}
          <button
            type="button"
            className="secondary-btn small-btn"
            onClick={onRefresh}
            title="Atualizar fila"
          >
            <RefreshCw size={13} /> Atualizar
          </button>
          <button
            type="button"
            className="secondary-btn small-btn"
            onClick={() => setExpanded(v => !v)}
          >
            {expanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            {expanded ? 'Recolher' : 'Histórico'}
          </button>
        </div>
      </div>

      {visibleJobs.length > 0 && (
        <div className="queue-list">
          {visibleJobs.map(job => {
            const meta = STATUS_META[job.status] ?? STATUS_META.queued
            const isActive = job.status === 'queued' || job.status === 'running'
            const duration = formatDuration(job.started_at, job.finished_at)
            const summary = job.result_summary as
              | {
                  minzoom?: number
                  maxzoom?: number
                  collar_detected?: string
                  total_roofs?: number
                  total_area_m2?: number
                  model_name?: string
                  analysis_profile_label?: string
                  vegetation_filtered?: number
                  sam_refined_count?: number
                  aoi_applied?: boolean
                }
              | null

            return (
              <div key={job.id} className={`queue-item ${meta.className}`}>
                <div className="queue-item-top">
                  <div className="queue-item-info">
                    <span className={`job-badge ${meta.className}`}>
                      {job.status === 'running' && <RefreshCw size={11} className="spin" />}
                      {job.status === 'queued' && <Clock size={11} />}
                      {job.status === 'completed' && <CheckCircle2 size={11} />}
                      {job.status === 'failed' && <XCircle size={11} />}
                      {job.status === 'cancelled' && <Ban size={11} />}
                      {meta.label}
                    </span>
                    <strong>{JOB_TYPE_LABELS[job.job_type] ?? job.job_type}</strong>
                    {job.image_filename && (
                      <span className="queue-filename">{job.image_filename}</span>
                    )}
                  </div>

                  <div className="queue-item-right">
                    <span className="queue-meta-time">
                      {new Date(job.created_at).toLocaleTimeString('pt-BR')}
                      {duration ? ` · ${duration}` : ''}
                    </span>
                    <span className="queue-pct">{job.progress}%</span>
                    {isActive && (
                      <button
                        type="button"
                        className="danger-btn small-btn"
                        disabled={cancellingId === job.id}
                        onClick={() => void handleCancel(job.id)}
                      >
                        {cancellingId === job.id ? 'Cancelando...' : 'Cancelar'}
                      </button>
                    )}
                  </div>
                </div>

                <div
                  className="progress-track"
                  role="progressbar"
                  aria-valuenow={job.progress}
                  aria-valuemin={0}
                  aria-valuemax={100}
                >
                  <div
                    className={`progress-fill ${meta.className}`}
                    style={{ width: `${Math.min(100, Math.max(0, job.progress))}%` }}
                  />
                </div>

                {job.status === 'completed' && summary && summary.total_roofs !== undefined && (
                  <div className="queue-subtext ok">
                    {summary.analysis_profile_label ? `[${summary.analysis_profile_label}] ` : ''}
                    {summary.aoi_applied ? 'Recorte AOI · ' : ''}
                    {summary.total_roofs} telhado(s) detectado(s)
                    {summary.total_area_m2 !== undefined
                      ? ` · ${Number(summary.total_area_m2).toFixed(1)} m²`
                      : ''}
                    {summary.model_name ? ` · ${summary.model_name}` : ''}
                    {summary.vegetation_filtered
                      ? ` · ${summary.vegetation_filtered} vegetação filtrada`
                      : ''}
                    {summary.sam_refined_count
                      ? ` · ${summary.sam_refined_count} bordas SAM`
                      : ''}
                  </div>
                )}

                {job.status === 'completed' &&
                  summary &&
                  summary.total_roofs === undefined &&
                  summary.maxzoom !== undefined && (
                    <div className="queue-subtext ok">
                      Pirâmides prontas · Zoom Z{summary.minzoom ?? 0}–Z{summary.maxzoom}
                      {summary.collar_detected && summary.collar_detected !== 'none'
                        ? ` · Fundo ${summary.collar_detected === 'white' ? 'branco' : 'preto'} recortado`
                        : ''}
                    </div>
                  )}

                {job.error_message && (
                  <div className="queue-subtext err">{job.error_message}</div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}
