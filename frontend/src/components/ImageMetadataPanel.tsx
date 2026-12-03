import { useEffect, useState } from 'react'
import { Images, Trash2, Download, Save, Sparkles } from 'lucide-react'
import type { ImageAsset } from '../types'
import {
  formatBytes,
  formatDateInputValue,
  getImageDownloadUrl,
  getImagePreviewUrl,
} from '../services/api'

type ImageMetadataPanelProps = {
  selectedImage: ImageAsset | null
  refreshKey?: number
  onUpdateAcquisitionDate: (imageId: string, acquisitionDate: string | null) => Promise<void>
  onDeleteImage: (image: ImageAsset) => Promise<void>
  onOpenDetectModal: () => void
}

export function ImageMetadataPanel({
  selectedImage,
  refreshKey = 0,
  onUpdateAcquisitionDate,
  onDeleteImage,
  onOpenDetectModal,
}: ImageMetadataPanelProps) {
  const [dateInput, setDateInput] = useState('')
  const [savingDate, setSavingDate] = useState(false)
  const [previewError, setPreviewError] = useState(false)

  useEffect(() => {
    setDateInput(formatDateInputValue(selectedImage?.acquisition_date ?? null))
    setPreviewError(false)
  }, [selectedImage, refreshKey])

  async function handleSaveDate(e: React.FormEvent) {
    e.preventDefault()
    if (!selectedImage) return
    setSavingDate(true)
    try {
      await onUpdateAcquisitionDate(selectedImage.id, dateInput ? dateInput : null)
    } finally {
      setSavingDate(false)
    }
  }

  return (
    <div className="panel details-panel">
      <div className="panel-heading">
        <div>
          <h2>Metadados da imagem</h2>
          <p>Informações extraídas automaticamente</p>
        </div>
        {selectedImage && (
          <span className={`tag ${selectedImage.is_cog ? 'cog-yes' : 'cog-no'}`}>
            {selectedImage.is_cog ? 'COG Nativo' : 'COG Derivado'}
          </span>
        )}
      </div>

      {selectedImage ? (
        <div className="metadata">
          <div className="preview-box">
            {!previewError ? (
              <img
                key={`${selectedImage.id}-${refreshKey}`}
                src={getImagePreviewUrl(selectedImage.id, true, refreshKey)}
                alt={`Prévia de ${selectedImage.original_filename}`}
                onError={() => setPreviewError(true)}
              />
            ) : (
              <div className="preview-fallback">
                <Images size={22} />
                <span>Prévia indisponível</span>
              </div>
            )}
          </div>

          <div className="file-name">
            <div className="file-icon">
              <Images size={20} />
            </div>
            <div>
              <strong>{selectedImage.original_filename}</strong>
              <small>{formatBytes(selectedImage.file_size_bytes)}</small>
            </div>
          </div>

          <div className="meta-row">
            <span>Dimensões</span>
            <strong>
              {selectedImage.width.toLocaleString()} × {selectedImage.height.toLocaleString()} px
            </strong>
          </div>
          <div className="meta-row">
            <span>Bandas / Tipo (dtype)</span>
            <strong>
              {selectedImage.band_count} ({selectedImage.dtype ?? 'N/D'})
            </strong>
          </div>
          <div className="meta-row">
            <span>Sistema de referência</span>
            <strong>{selectedImage.crs}</strong>
          </div>
          <div className="meta-row">
            <span>Resolução X / Y</span>
            <strong>
              {selectedImage.resolution_x?.toFixed(5)} × {selectedImage.resolution_y?.toFixed(5)}{' '}
              {selectedImage.resolution_unit}
            </strong>
          </div>
          {selectedImage.resolution_meters_approx !== null && (
            <div className="meta-row">
              <span>Resolução métrica aprox.</span>
              <strong>{selectedImage.resolution_meters_approx.toFixed(4)} m/px</strong>
            </div>
          )}
          <div className="meta-row">
            <span>Valor NoData</span>
            <strong>
              {selectedImage.nodata_value !== null ? selectedImage.nodata_value : 'Não definido'}
            </strong>
          </div>

          <form className="meta-date-form" onSubmit={handleSaveDate}>
            <label htmlFor="meta-acquisition-date">Data de aquisição da imagem</label>
            <div className="meta-date-controls">
              <input
                id="meta-acquisition-date"
                type="date"
                value={dateInput}
                onChange={e => setDateInput(e.target.value)}
              />
              <button
                type="submit"
                className="secondary-btn small-btn"
                disabled={savingDate}
                title="Salvar data de aquisição"
              >
                <Save size={14} /> {savingDate ? 'Salvando...' : 'Salvar'}
              </button>
            </div>
          </form>

          <div className="meta-row">
            <span>Importada em</span>
            <strong>{new Date(selectedImage.created_at).toLocaleString('pt-BR')}</strong>
          </div>

          <div className="metadata-actions">
            <button
              type="button"
              className="primary-btn metadata-detect-btn"
              onClick={onOpenDetectModal}
            >
              <Sparkles size={15} /> Detectar telhados (IA)
            </button>
            <div className="metadata-secondary-actions">
              <a className="download-link" href={getImageDownloadUrl(selectedImage.id)}>
                <Download size={14} /> Baixar arquivo original
              </a>
              <button
                type="button"
                className="danger-btn small-btn"
                onClick={() => void onDeleteImage(selectedImage)}
              >
                <Trash2 size={14} /> Excluir imagem
              </button>
            </div>
          </div>
        </div>
      ) : (
        <div className="empty-state">
          Selecione um projeto e importe uma imagem para consultar seus metadados.
        </div>
      )}
    </div>
  )
}
