import { Trash2 } from 'lucide-react'
import type { ImageAsset } from '../types'
import { formatBytes, getImagePreviewUrl } from '../services/api'

type ImageLibraryTableProps = {
  images: ImageAsset[]
  selectedImage: ImageAsset | null
  onSelectImage: (image: ImageAsset) => void
  onDeleteImage: (image: ImageAsset) => Promise<void>
}

export function ImageLibraryTable({
  images,
  selectedImage,
  onSelectImage,
  onDeleteImage,
}: ImageLibraryTableProps) {
  return (
    <section className="panel table-panel">
      <div className="panel-heading">
        <div>
          <h2>Biblioteca de imagens</h2>
          <p>{images.length} arquivo(s) associado(s) ao projeto selecionado</p>
        </div>
      </div>

      {images.length ? (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>ARQUIVO</th>
                <th>DIMENSÕES</th>
                <th>CRS</th>
                <th>RESOLUÇÃO</th>
                <th>DATA DA IMAGEM</th>
                <th>TAMANHO</th>
                <th>STATUS</th>
                <th>AÇÕES</th>
              </tr>
            </thead>
            <tbody>
              {images.map(img => (
                <tr
                  key={img.id}
                  onClick={() => onSelectImage(img)}
                  className={selectedImage?.id === img.id ? 'selected-row' : ''}
                >
                  <td>
                    <div className="table-file-cell">
                      <img
                        className="table-thumb"
                        src={getImagePreviewUrl(img.id)}
                        alt=""
                        loading="lazy"
                      />
                      <div>
                        <strong>{img.original_filename}</strong>
                        <small>
                          {img.id.slice(0, 8)} · {img.dtype ?? 'raster'}
                        </small>
                      </div>
                    </div>
                  </td>
                  <td>
                    {img.width.toLocaleString()} × {img.height.toLocaleString()}
                  </td>
                  <td>{img.crs}</td>
                  <td>
                    {img.resolution_x?.toFixed(4)} × {img.resolution_y?.toFixed(4)}{' '}
                    {img.resolution_unit}
                  </td>
                  <td>
                    {img.acquisition_date
                      ? new Date(img.acquisition_date).toLocaleDateString('pt-BR', {
                          timeZone: 'UTC',
                        })
                      : '—'}
                  </td>
                  <td>{formatBytes(img.file_size_bytes)}</td>
                  <td>
                    <span className="validated">
                      <i /> Validada
                    </span>
                  </td>
                  <td>
                    <button
                      type="button"
                      className="icon-danger-btn"
                      title="Excluir imagem"
                      onClick={e => {
                        e.stopPropagation()
                        void onDeleteImage(img)
                      }}
                    >
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="empty-state">Nenhuma imagem importada neste projeto.</div>
      )}
    </section>
  )
}
