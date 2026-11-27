import { useRef, useState } from 'react'
import {
  Building2,
  Maximize2,
  Scale,
  PieChart,
  Download,
  FileText,
  FileSpreadsheet,
  Database,
  Archive,
  Pentagon,
  Upload,
  Trash2,
  Filter,
  MapPinned,
  Layers3,
  RefreshCw,
} from 'lucide-react'
import type {
  AoiCategory,
  AreaOfInterest,
  DetectionRun,
  DetectionSummary,
  ImageAsset,
  ProjectAnalytics,
} from '../types'
import { getDetectionExportUrl, getDetectionPdfReportUrl } from '../services/api'

const CATEGORY_LABELS: Record<string, string> = {
  bairro: 'Bairro',
  quadra: 'Quadra',
  lote: 'Lote',
  setor_censitario: 'Setor Censitário',
  custom: 'Personalizada',
}

function fmtNum(val: number, decimals = 2): string {
  return val.toLocaleString('pt-BR', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })
}

type AnalyticsDashboardProps = {
  projectName: string | null
  images: ImageAsset[]
  selectedImage: ImageAsset | null
  onSelectImage: (image: ImageAsset) => void
  detections: DetectionRun[]
  selectedRunId: string | null
  onSelectRun: (runId: string) => void
  aois: AreaOfInterest[]
  selectedAoiId: string | null
  onSelectAoi: (aoiId: string | null) => void
  includeRejected: boolean
  onToggleIncludeRejected: (value: boolean) => void
  summary: DetectionSummary | null
  projectAnalytics: ProjectAnalytics | null
  loadingAnalytics: boolean
  onRefreshAnalytics: () => void
  onRequestDrawAoiOnMap: () => void
  onImportAoiFile: (file: File, options: { name?: string; category: AoiCategory }) => Promise<void>
  onDeleteAoi: (aoi: AreaOfInterest) => Promise<void>
  onOpenOnMap: (aoiId: string | null) => void
}

export function AnalyticsDashboard({
  projectName,
  images,
  selectedImage,
  onSelectImage,
  detections,
  selectedRunId,
  onSelectRun,
  aois,
  selectedAoiId,
  onSelectAoi,
  includeRejected,
  onToggleIncludeRejected,
  summary,
  projectAnalytics,
  loadingAnalytics,
  onRefreshAnalytics,
  onRequestDrawAoiOnMap,
  onImportAoiFile,
  onDeleteAoi,
  onOpenOnMap,
}: AnalyticsDashboardProps) {
  const [importCategory, setImportCategory] = useState<AoiCategory>('bairro')
  const [importName, setImportName] = useState('')
  const [importing, setImporting] = useState(false)
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const completedRuns = detections.filter(run => run.status === 'completed')
  const selectedAoi = aois.find(item => item.id === selectedAoiId) ?? null
  const maxBucketCount = summary
    ? Math.max(...summary.area_distribution.map(b => b.count), 1)
    : 1

  const reviewTotal = summary
    ? summary.approved_roofs +
      summary.edited_roofs +
      summary.unreviewed_roofs +
      (includeRejected ? summary.rejected_roofs : 0)
    : 0

  async function handleFileSelected(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setImporting(true)
    try {
      await onImportAoiFile(file, {
        name: importName.trim() || undefined,
        category: importCategory,
      })
      setImportName('')
    } finally {
      setImporting(false)
    }
  }

  return (
    <div className="analytics-view">
      <section className="panel analytics-filter-bar" aria-label="Filtros e exportação da análise">
        <div className="analytics-controls-row">
          <div className="analytics-field">
            <label htmlFor="analytics-image-select">IMAGEM ANALISADA</label>
            <select
              id="analytics-image-select"
              value={selectedImage?.id ?? ''}
              disabled={images.length === 0}
              onChange={e => {
                const found = images.find(img => img.id === e.target.value)
                if (found) onSelectImage(found)
              }}
            >
              {images.length === 0 ? (
                <option value="">Nenhuma imagem no projeto</option>
              ) : (
                images.map(img => (
                  <option key={img.id} value={img.id}>
                    {img.original_filename}
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="analytics-field">
            <label htmlFor="analytics-run-select">EXECUÇÃO DE DETECÇÃO</label>
            <select
              id="analytics-run-select"
              value={selectedRunId ?? ''}
              disabled={completedRuns.length === 0}
              onChange={e => onSelectRun(e.target.value)}
            >
              {completedRuns.length === 0 ? (
                <option value="">Sem detecções concluídas</option>
              ) : (
                completedRuns.map(run => (
                  <option key={run.id} value={run.id}>
                    {new Date(run.created_at).toLocaleString('pt-BR', {
                      day: '2-digit',
                      month: '2-digit',
                      hour: '2-digit',
                      minute: '2-digit',
                    })}{' '}
                    · {run.total_roofs} telhados · {run.model_name}
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="analytics-field">
            <label htmlFor="analytics-aoi-select">FILTRO POR ÁREA DE INTERESSE (AOI)</label>
            <select
              id="analytics-aoi-select"
              value={selectedAoiId ?? ''}
              onChange={e => onSelectAoi(e.target.value || null)}
            >
              <option value="">Imagem inteira (todas as áreas)</option>
              {aois.map(aoi => (
                <option key={aoi.id} value={aoi.id}>
                  {aoi.name} ({CATEGORY_LABELS[aoi.category] ?? aoi.category} · {fmtNum(aoi.area_ha, 2)} ha)
                </option>
              ))}
            </select>
          </div>

          <div className="analytics-toggle-wrap">
            <label className="checkbox-inline">
              <input
                type="checkbox"
                checked={includeRejected}
                onChange={e => onToggleIncludeRejected(e.target.checked)}
              />
              <span>Incluir rejeitados</span>
            </label>
            <button
              type="button"
              className="secondary-btn small-btn"
              onClick={onRefreshAnalytics}
              disabled={loadingAnalytics}
              title="Recalcular métricas a partir do PostGIS"
            >
              <RefreshCw size={13} className={loadingAnalytics ? 'spin' : ''} /> Atualizar
            </button>
          </div>
        </div>

        <div className="export-bar">
          <span className="export-bar-label">
            <Download size={13} /> Exportar {selectedAoi ? `AOI "${selectedAoi.name}"` : 'execução ativa'}:
          </span>
          <div className="export-btn-group">
            {selectedRunId ? (
              <>
                <a
                  className="export-btn"
                  href={getDetectionExportUrl(selectedRunId, 'geojson', {
                    aoiId: selectedAoiId,
                    includeRejected,
                  })}
                  download
                >
                  <FileText size={13} /> GeoJSON
                </a>
                <a
                  className="export-btn"
                  href={getDetectionExportUrl(selectedRunId, 'gpkg', {
                    aoiId: selectedAoiId,
                    includeRejected,
                  })}
                  download
                >
                  <Database size={13} /> GeoPackage (.gpkg)
                </a>
                <a
                  className="export-btn"
                  href={getDetectionExportUrl(selectedRunId, 'shp', {
                    aoiId: selectedAoiId,
                    includeRejected,
                  })}
                  download
                >
                  <Archive size={13} /> Shapefile (.zip)
                </a>
                <a
                  className="export-btn"
                  href={getDetectionExportUrl(selectedRunId, 'csv', {
                    aoiId: selectedAoiId,
                    includeRejected,
                  })}
                  download
                >
                  <FileSpreadsheet size={13} /> CSV (Excel)
                </a>
                <a
                  className="export-btn primary-export"
                  href={getDetectionPdfReportUrl(selectedRunId, {
                    aoiId: selectedAoiId,
                    includeRejected,
                  })}
                  download
                >
                  <FileText size={13} /> Relatório PDF
                </a>
              </>
            ) : (
              <span className="export-disabled-note">
                Execute uma detecção de telhados para habilitar as exportações SIG e PDF.
              </span>
            )}
          </div>
        </div>
      </section>

      {summary ? (
        <>
          <section className="kpi-grid" aria-label="Indicadores de área construída">
            <article className="kpi-card">
              <div className="kpi-card-top">
                <span className="kpi-label">TOTAL DE EDIFICAÇÕES</span>
                <span className="kpi-icon emerald">
                  <Building2 size={17} />
                </span>
              </div>
              <strong className="kpi-value">{summary.total_roofs.toLocaleString('pt-BR')}</strong>
              <span className="kpi-sub">
                {summary.approved_roofs} aprov. · {summary.edited_roofs} edit. · {summary.rejected_roofs}{' '}
                rejeit.
              </span>
            </article>

            <article className="kpi-card">
              <div className="kpi-card-top">
                <span className="kpi-label">ÁREA CONSTRUÍDA TOTAL</span>
                <span className="kpi-icon teal">
                  <Maximize2 size={17} />
                </span>
              </div>
              <strong className="kpi-value">{fmtNum(summary.total_area_m2, 1)} m²</strong>
              <span className="kpi-sub">
                {fmtNum(summary.total_area_ha, 4)} hectares · Perím. {fmtNum(summary.total_perimeter_m, 0)} m
              </span>
            </article>

            <article className="kpi-card">
              <div className="kpi-card-top">
                <span className="kpi-label">ÁREA MÉDIA / MEDIANA</span>
                <span className="kpi-icon sky">
                  <Scale size={17} />
                </span>
              </div>
              <strong className="kpi-value">{fmtNum(summary.mean_area_m2, 1)} m²</strong>
              <span className="kpi-sub">
                Mediana {fmtNum(summary.median_area_m2, 1)} m² · {fmtNum(summary.min_area_m2, 1)}–
                {fmtNum(summary.max_area_m2, 1)} m²
              </span>
            </article>

            <article className={`kpi-card ${summary.aoi ? 'kpi-card-aoi' : ''}`}>
              <div className="kpi-card-top">
                <span className="kpi-label">
                  {summary.aoi ? `TAXA DE OCUPAÇÃO · ${summary.aoi.name}` : 'TAXA DE OCUPAÇÃO (AOI)'}
                </span>
                <span className="kpi-icon violet">
                  <PieChart size={17} />
                </span>
              </div>
              <strong className="kpi-value">
                {summary.occupation_rate_pct !== null
                  ? `${fmtNum(summary.occupation_rate_pct, 2)}%`
                  : '—'}
              </strong>
              <span className="kpi-sub">
                {summary.aoi && summary.aoi_area_m2 !== null
                  ? `Área da AOI: ${fmtNum(summary.aoi_area_m2, 1)} m² (${fmtNum(summary.aoi_area_ha ?? 0, 3)} ha)`
                  : 'Selecione ou desenhe uma AOI para medir ocupação'}
              </span>
            </article>
          </section>

          <section className="analytics-charts-grid">
            <div className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Distribuição por faixa de área construída</h2>
                  <p>
                    Agrupamento de edificações por porte (cálculo métrico PostGIS · {summary.image_crs})
                  </p>
                </div>
                <span className="tag">{summary.total_roofs} telhados</span>
              </div>
              <div className="bucket-chart">
                {summary.area_distribution.map((bucket, idx) => {
                  const widthPct = Math.round((bucket.count / maxBucketCount) * 100)
                  return (
                    <div key={bucket.key} className="bucket-row">
                      <div className="bucket-header">
                        <strong>{bucket.label}</strong>
                        <span>
                          {bucket.count} un. ({fmtNum(bucket.percentage, 1)}%) ·{' '}
                          <b>{fmtNum(bucket.total_area_m2, 1)} m²</b>
                        </span>
                      </div>
                      <div className="bucket-track">
                        <div
                          className={`bucket-fill bucket-color-${idx}`}
                          style={{ width: `${bucket.count > 0 ? Math.max(widthPct, 2) : 0}%` }}
                        />
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>

            <div className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Status de curadoria e origem</h2>
                  <p>
                    Modelo {summary.model_name} ({summary.model_version})
                  </p>
                </div>
                {summary.aoi && (
                  <button
                    type="button"
                    className="secondary-btn small-btn"
                    onClick={() => onOpenOnMap(summary.aoi?.id ?? null)}
                  >
                    <MapPinned size={12} /> Ver AOI no mapa
                  </button>
                )}
              </div>
              <div className="review-breakdown-body">
                <div className="stacked-bar" aria-label="Proporção de revisão dos polígonos">
                  {reviewTotal > 0 ? (
                    <>
                      {summary.approved_roofs > 0 && (
                        <div
                          className="stack-seg seg-approved"
                          style={{ width: `${(summary.approved_roofs / reviewTotal) * 100}%` }}
                          title={`Aprovados: ${summary.approved_roofs}`}
                        />
                      )}
                      {summary.edited_roofs > 0 && (
                        <div
                          className="stack-seg seg-edited"
                          style={{ width: `${(summary.edited_roofs / reviewTotal) * 100}%` }}
                          title={`Editados: ${summary.edited_roofs}`}
                        />
                      )}
                      {summary.unreviewed_roofs > 0 && (
                        <div
                          className="stack-seg seg-unreviewed"
                          style={{ width: `${(summary.unreviewed_roofs / reviewTotal) * 100}%` }}
                          title={`Pendentes: ${summary.unreviewed_roofs}`}
                        />
                      )}
                      {includeRejected && summary.rejected_roofs > 0 && (
                        <div
                          className="stack-seg seg-rejected"
                          style={{ width: `${(summary.rejected_roofs / reviewTotal) * 100}%` }}
                          title={`Rejeitados: ${summary.rejected_roofs}`}
                        />
                      )}
                    </>
                  ) : (
                    <div className="stack-seg seg-empty" style={{ width: '100%' }} />
                  )}
                </div>

                <div className="review-stats-grid">
                  <div className="review-stat-tile">
                    <span className="dot dot-approved" />
                    <div>
                      <small>Aprovados</small>
                      <strong>{summary.approved_roofs}</strong>
                    </div>
                  </div>
                  <div className="review-stat-tile">
                    <span className="dot dot-edited" />
                    <div>
                      <small>Editados</small>
                      <strong>{summary.edited_roofs}</strong>
                    </div>
                  </div>
                  <div className="review-stat-tile">
                    <span className="dot dot-unreviewed" />
                    <div>
                      <small>Não revisados (IA)</small>
                      <strong>{summary.unreviewed_roofs}</strong>
                    </div>
                  </div>
                  <div className="review-stat-tile">
                    <span className="dot dot-rejected" />
                    <div>
                      <small>Rejeitados</small>
                      <strong>{summary.rejected_roofs}</strong>
                    </div>
                  </div>
                </div>

                <div className="origin-strip">
                  <span>
                    Origem: <strong>{summary.total_roofs - summary.manual_roofs} IA</strong> ·{' '}
                    <strong>{summary.manual_roofs} manual</strong>
                  </span>
                  <span>
                    GSD:{' '}
                    <strong>
                      {summary.resolution_meters_approx
                        ? `${summary.resolution_meters_approx.toFixed(3)} m/px`
                        : 'N/D'}
                    </strong>
                  </span>
                </div>
              </div>
            </div>
          </section>
        </>
      ) : (
        <section className="panel empty-analytics-card">
          <Building2 size={28} />
          <strong>Nenhuma detecção concluída selecionada</strong>
          <p>
            Vá para <b>Imagens e projetos</b>, selecione um ortomosaico de alta resolução e execute a
            detecção de telhados por IA para visualizar métricas e exportações aqui.
          </p>
        </section>
      )}

      <section className="panel aoi-manager-panel">
        <div className="panel-heading">
          <div>
            <h2>Áreas de Interesse (AOIs) — {projectName ?? 'Projeto'}</h2>
            <p>
              Cadastre bairros, quadras, lotes ou setores censitários para filtrar edificações e medir
              taxa de ocupação com interseção espacial PostGIS.
            </p>
          </div>
          <div className="aoi-manager-actions">
            <button
              type="button"
              className="primary-btn small-btn"
              onClick={onRequestDrawAoiOnMap}
              disabled={!selectedImage}
            >
              <Pentagon size={13} /> Desenhar AOI no mapa
            </button>
          </div>
        </div>

        <div className="aoi-import-strip">
          <input
            type="text"
            placeholder="Nome opcional para AOI importada"
            value={importName}
            onChange={e => setImportName(e.target.value)}
            aria-label="Nome opcional para AOI importada"
          />
          <select
            value={importCategory}
            onChange={e => setImportCategory(e.target.value as AoiCategory)}
            aria-label="Categoria da AOI"
          >
            <option value="bairro">Bairro</option>
            <option value="quadra">Quadra</option>
            <option value="lote">Lote</option>
            <option value="setor_censitario">Setor Censitário</option>
            <option value="custom">Personalizada</option>
          </select>
          <input
            ref={fileInputRef}
            type="file"
            accept=".geojson,.json,.gpkg"
            style={{ display: 'none' }}
            onChange={e => void handleFileSelected(e)}
          />
          <button
            type="button"
            className="secondary-btn small-btn"
            disabled={importing || !projectName}
            onClick={() => fileInputRef.current?.click()}
          >
            <Upload size={13} /> {importing ? 'Importando...' : 'Importar GeoJSON / GPKG'}
          </button>
          {selectedAoiId && (
            <button
              type="button"
              className="secondary-btn small-btn"
              onClick={() => onSelectAoi(null)}
            >
              <Filter size={12} /> Limpar filtro AOI
            </button>
          )}
        </div>

        {aois.length === 0 ? (
          <div className="empty-state">
            Nenhuma AOI cadastrada neste projeto ainda. Desenhe uma região no mapa ou importe um arquivo
            GeoJSON / GeoPackage (.gpkg).
          </div>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>ÁREA DE INTERESSE</th>
                  <th>CATEGORIA</th>
                  <th>ÁREA DA AOI</th>
                  <th>EDIFICAÇÕES</th>
                  <th>ÁREA CONSTRUÍDA</th>
                  <th>OCUPAÇÃO (%)</th>
                  <th>AÇÕES</th>
                </tr>
              </thead>
              <tbody>
                {aois.map(aoi => {
                  const breakdown =
                    summary?.aoi_breakdown.find(b => b.aoi_id === aoi.id) ??
                    projectAnalytics?.aoi_breakdown.find(b => b.aoi_id === aoi.id)
                  const isSelected = aoi.id === selectedAoiId
                  const occ = breakdown?.occupation_rate_pct ?? 0
                  return (
                    <tr
                      key={aoi.id}
                      className={isSelected ? 'selected-row' : ''}
                      onClick={() => onSelectAoi(isSelected ? null : aoi.id)}
                    >
                      <td>
                        <strong>{aoi.name}</strong>
                        <small>
                          Origem: {aoi.source.toUpperCase()}
                          {aoi.description ? ` · ${aoi.description}` : ''}
                        </small>
                      </td>
                      <td>
                        <span className="tag">{CATEGORY_LABELS[aoi.category] ?? aoi.category}</span>
                      </td>
                      <td>
                        <strong>{fmtNum(aoi.area_m2, 1)} m²</strong>
                        <small>{fmtNum(aoi.area_ha, 3)} ha</small>
                      </td>
                      <td>
                        <strong>{breakdown ? breakdown.roof_count : 0}</strong>
                      </td>
                      <td>
                        <strong>{fmtNum(breakdown?.built_area_m2 ?? 0, 1)} m²</strong>
                        <small>{fmtNum(breakdown?.built_area_ha ?? 0, 4)} ha</small>
                      </td>
                      <td>
                        <div className="occ-cell">
                          <strong>{fmtNum(occ, 2)}%</strong>
                          <div className="occ-mini-bar">
                            <div style={{ width: `${Math.min(100, occ)}%` }} />
                          </div>
                        </div>
                      </td>
                      <td>
                        <div className="table-action-row" onClick={e => e.stopPropagation()}>
                          <button
                            type="button"
                            className={`secondary-btn small-btn ${isSelected ? 'active-filter-btn' : ''}`}
                            onClick={() => onSelectAoi(isSelected ? null : aoi.id)}
                            title="Filtrar métricas e exportação por esta AOI"
                          >
                            <Filter size={12} /> {isSelected ? 'Filtrando' : 'Filtrar'}
                          </button>
                          <button
                            type="button"
                            className="secondary-btn small-btn"
                            onClick={() => onOpenOnMap(aoi.id)}
                            title="Abrir esta AOI filtrada no mapa"
                          >
                            <MapPinned size={12} /> Mapa
                          </button>
                          <button
                            type="button"
                            className="icon-danger-btn"
                            onClick={() => void onDeleteAoi(aoi)}
                            title="Excluir AOI"
                            aria-label={`Excluir AOI ${aoi.name}`}
                          >
                            <Trash2 size={13} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {projectAnalytics && (
        <section className="panel table-panel">
          <div className="panel-heading">
            <div>
              <h2>Consolidação do projeto — {projectAnalytics.project_name}</h2>
              <p>
                Última detecção concluída por imagem · {projectAnalytics.analyzed_images} de{' '}
                {projectAnalytics.total_images} imagens analisadas ·{' '}
                {projectAnalytics.total_roofs.toLocaleString('pt-BR')} edificações (
                {fmtNum(projectAnalytics.total_area_m2, 1)} m² / {fmtNum(projectAnalytics.total_area_ha, 3)}{' '}
                ha)
              </p>
            </div>
            <span className="tag">
              <Layers3 size={11} /> Consolidado
            </span>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>IMAGEM</th>
                  <th>MODELO / EXECUÇÃO</th>
                  <th>EDIFICAÇÕES</th>
                  <th>ÁREA CONSTRUÍDA</th>
                  <th>ÁREA MÉDIA</th>
                  <th>AÇÃO</th>
                </tr>
              </thead>
              <tbody>
                {projectAnalytics.images.map(item => (
                  <tr
                    key={item.image_id}
                    className={selectedImage?.id === item.image_id ? 'selected-row' : ''}
                  >
                    <td>
                      <strong>{item.image_filename}</strong>
                      <small>
                        {item.resolution_meters_approx
                          ? `GSD ${item.resolution_meters_approx.toFixed(3)} m/px`
                          : 'GSD N/D'}
                      </small>
                    </td>
                    <td>
                      {item.model_name ? (
                        <>
                          <strong>{item.model_name}</strong>
                          <small>
                            {item.run_created_at
                              ? new Date(item.run_created_at).toLocaleString('pt-BR')
                              : ''}
                          </small>
                        </>
                      ) : (
                        <small>Ainda não analisada</small>
                      )}
                    </td>
                    <td>
                      <strong>{item.roof_count.toLocaleString('pt-BR')}</strong>
                    </td>
                    <td>
                      <strong>{fmtNum(item.built_area_m2, 1)} m²</strong>
                      <small>{fmtNum(item.built_area_ha, 4)} ha</small>
                    </td>
                    <td>{fmtNum(item.mean_area_m2, 1)} m²</td>
                    <td>
                      <button
                        type="button"
                        className="secondary-btn small-btn"
                        onClick={() => {
                          const img = images.find(i => i.id === item.image_id)
                          if (img) onSelectImage(img)
                          if (item.latest_run_id) onSelectRun(item.latest_run_id)
                        }}
                      >
                        Inspecionar
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  )
}
