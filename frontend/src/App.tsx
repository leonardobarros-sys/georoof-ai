import { useEffect, useMemo, useState } from 'react'
import { MapContainer, TileLayer, GeoJSON, useMap } from 'react-leaflet'
import L from 'leaflet'
import { Upload, Plus, Satellite, MapPinned, Images, RefreshCw, CheckCircle2, AlertCircle, Layers3 } from 'lucide-react'
import type { Project, ImageAsset } from './types'

const API = 'http://localhost:8000/api'

function FitBounds({ image }: { image: ImageAsset | null }) {
  const map = useMap()
  useEffect(() => {
    if (!image?.footprint_geojson) return
    const layer = L.geoJSON(image.footprint_geojson as any)
    const bounds = layer.getBounds()
    if (bounds.isValid()) map.fitBounds(bounds.pad(0.2))
  }, [image, map])
  return null
}

function formatBytes(bytes: number) {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

export default function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [images, setImages] = useState<ImageAsset[]>([])
  const [selectedProject, setSelectedProject] = useState('')
  const [selectedImage, setSelectedImage] = useState<ImageAsset | null>(null)
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [showProjectForm, setShowProjectForm] = useState(false)
  const [projectName, setProjectName] = useState('')
  const [municipality, setMunicipality] = useState('Santa Luzia')
  const [state, setState] = useState('MA')
  const [apiStatus, setApiStatus] = useState<'checking' | 'online' | 'offline'>('checking')

  const currentProject = projects.find(p => p.id === selectedProject)
  const totalSize = useMemo(() => images.reduce((sum, image) => sum + image.file_size_bytes, 0), [images])

  async function loadProjects() {
    const response = await fetch(`${API}/projects`)
    if (!response.ok) throw new Error('Não foi possível carregar os projetos.')
    const data: Project[] = await response.json()
    setProjects(data)
    if (!selectedProject && data.length) setSelectedProject(data[0].id)
  }

  async function loadImages(projectId = selectedProject) {
    if (!projectId) { setImages([]); setSelectedImage(null); return }
    const response = await fetch(`${API}/images?project_id=${projectId}`)
    if (!response.ok) throw new Error('Não foi possível carregar as imagens.')
    const data: ImageAsset[] = await response.json()
    setImages(data)
    setSelectedImage(data[0] ?? null)
  }

  useEffect(() => {
    loadProjects().catch(e => setError(e.message))
  }, [])

  useEffect(() => {
    loadImages(selectedProject).catch(e => setError(e.message))
  }, [selectedProject])

  useEffect(() => {
    let active = true

    async function checkApi() {
      try {
        const response = await fetch(`${API}/health`, { cache: 'no-store' })
        if (!response.ok) throw new Error('API indisponível')
        const data = await response.json()
        if (active) setApiStatus(data.status === 'ok' ? 'online' : 'offline')
      } catch {
        if (active) setApiStatus('offline')
      }
    }

    checkApi()
    const interval = window.setInterval(checkApi, 10000)
    return () => {
      active = false
      window.clearInterval(interval)
    }
  }, [])

  async function createProject(e: React.FormEvent) {
    e.preventDefault()
    setError(''); setMessage('')
    try {
      const response = await fetch(`${API}/projects`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: projectName, municipality, state })
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'Erro ao criar projeto.')
      await loadProjects()
      setSelectedProject(data.id)
      setProjectName('')
      setShowProjectForm(false)
      setMessage('Projeto criado com sucesso.')
    } catch (e: any) { setError(e.message) }
  }

  async function uploadFile(file?: File) {
    if (!file || !selectedProject) return
    setLoading(true); setError(''); setMessage('')
    try {
      const form = new FormData()
      form.append('file', file)
      form.append('project_id', selectedProject)
      const response = await fetch(`${API}/images/upload`, { method: 'POST', body: form })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'Falha no envio da imagem.')
      await loadImages(selectedProject)
      setMessage(`Imagem ${file.name} importada e validada com sucesso.`)
    } catch (e: any) { setError(e.message) }
    finally { setLoading(false) }
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon"><Satellite size={23} /></div>
          <div><strong>GeoRoof <span>AI</span></strong><small>INTELIGÊNCIA GEOESPACIAL</small></div>
        </div>
        <div className="nav-label">WORKSPACE</div>
        <div className="nav-item active"><Layers3 size={18}/> Imagens e projetos</div>
        <div className="sidebar-bottom">
          <div className="status-dot" /> <span>Ambiente de desenvolvimento</span>
          <small>Versão 0.1.0</small>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div><span className="eyebrow">PLATAFORMA / INGESTÃO</span><h1>Central de imagens</h1></div>
          <div className="top-actions">
            <span className={apiStatus === 'online' ? 'online' : apiStatus === 'offline' ? 'offline' : ''}>
              <i/> {apiStatus === 'online' ? 'API conectada' : apiStatus === 'offline' ? 'API indisponível' : 'Verificando API'}
            </span>
          </div>
        </header>

        {error && <div className="notice error"><AlertCircle size={18}/>{error}</div>}
        {message && <div className="notice success"><CheckCircle2 size={18}/>{message}</div>}

        <section className="toolbar">
          <div className="project-select">
            <label>PROJETO TERRITORIAL</label>
            <select value={selectedProject} onChange={e => setSelectedProject(e.target.value)}>
              <option value="">Selecione um projeto</option>
              {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </div>
          <button className="secondary-btn" onClick={() => setShowProjectForm(v => !v)}><Plus size={17}/> Novo projeto</button>
          <label className={`primary-btn ${!selectedProject || loading ? 'disabled' : ''}`}>
            {loading ? <RefreshCw className="spin" size={17}/> : <Upload size={17}/>}
            {loading ? 'Processando...' : 'Importar GeoTIFF'}
            <input type="file" accept=".tif,.tiff,image/tiff" disabled={!selectedProject || loading}
              onChange={e => { uploadFile(e.target.files?.[0]); e.currentTarget.value = '' }} hidden />
          </label>
        </section>

        {showProjectForm && <form className="project-form" onSubmit={createProject}>
          <div><label>Nome do projeto</label><input required value={projectName} onChange={e => setProjectName(e.target.value)} placeholder="Ex.: Bairro Centro — piloto"/></div>
          <div><label>Município</label><input value={municipality} onChange={e => setMunicipality(e.target.value)}/></div>
          <div><label>UF</label><input maxLength={2} value={state} onChange={e => setState(e.target.value.toUpperCase())}/></div>
          <button className="primary-btn" type="submit">Salvar projeto</button>
        </form>}

        <section className="stats">
          <div className="stat-card"><div className="stat-icon blue"><Images size={19}/></div><div><small>IMAGENS IMPORTADAS</small><strong>{images.length}</strong></div></div>
          <div className="stat-card"><div className="stat-icon purple"><MapPinned size={19}/></div><div><small>PROJETO ATIVO</small><strong className="stat-project">{currentProject?.name ?? 'Nenhum'}</strong></div></div>
          <div className="stat-card"><div className="stat-icon green"><Layers3 size={19}/></div><div><small>ARMAZENAMENTO NO PROJETO</small><strong>{formatBytes(totalSize)}</strong></div></div>
        </section>

        <section className="content-grid">
          <div className="panel map-panel">
            <div className="panel-heading"><div><h2>Visualização geográfica</h2><p>Extensão espacial da imagem selecionada</p></div><span className="tag">EPSG:4326</span></div>
            <div className="map-wrap">
              <MapContainer center={[-3.9, -45.7]} zoom={12} scrollWheelZoom className="map">
                <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"/>
                {selectedImage?.footprint_geojson && <GeoJSON key={selectedImage.id} data={selectedImage.footprint_geojson as any} style={{ color: '#16a36a', weight: 2, fillColor: '#22c783', fillOpacity: 0.18 }}/>}
                <FitBounds image={selectedImage}/>
              </MapContainer>
              {!selectedImage && <div className="map-empty"><MapPinned size={30}/><strong>Nenhuma imagem selecionada</strong><span>Importe um GeoTIFF para visualizar sua extensão.</span></div>}
            </div>
          </div>

          <div className="panel details-panel">
            <div className="panel-heading"><div><h2>Metadados da imagem</h2><p>Informações extraídas automaticamente</p></div></div>
            {selectedImage ? <div className="metadata">
              <div className="file-name"><div className="file-icon"><Images size={20}/></div><div><strong>{selectedImage.original_filename}</strong><small>{formatBytes(selectedImage.file_size_bytes)}</small></div></div>
              <div className="meta-row"><span>Dimensões</span><strong>{selectedImage.width.toLocaleString()} × {selectedImage.height.toLocaleString()} px</strong></div>
              <div className="meta-row"><span>Bandas</span><strong>{selectedImage.band_count}</strong></div>
              <div className="meta-row"><span>Sistema de referência</span><strong>{selectedImage.crs}</strong></div>
              <div className="meta-row"><span>Resolução X</span><strong>{selectedImage.resolution_x?.toFixed(5)} {selectedImage.resolution_unit}</strong></div>
              <div className="meta-row"><span>Resolução Y</span><strong>{selectedImage.resolution_y?.toFixed(5)} {selectedImage.resolution_unit}</strong></div>
              <div className="meta-row"><span>Importada em</span><strong>{new Date(selectedImage.created_at).toLocaleString('pt-BR')}</strong></div>
              <a className="download-link" href={`${API}/images/${selectedImage.id}/download`}>Baixar arquivo original</a>
            </div> : <div className="empty-state">Selecione um projeto e importe uma imagem para consultar seus metadados.</div>}
          </div>
        </section>

        <section className="panel table-panel">
          <div className="panel-heading"><div><h2>Biblioteca de imagens</h2><p>{images.length} arquivo(s) associado(s) ao projeto selecionado</p></div></div>
          {images.length ? <div className="table-scroll"><table><thead><tr><th>ARQUIVO</th><th>DIMENSÕES</th><th>CRS</th><th>RESOLUÇÃO</th><th>TAMANHO</th><th>STATUS</th></tr></thead>
            <tbody>{images.map(img => <tr key={img.id} onClick={() => setSelectedImage(img)} className={selectedImage?.id === img.id ? 'selected-row' : ''}>
              <td><strong>{img.original_filename}</strong><small>{img.id.slice(0, 8)}</small></td>
              <td>{img.width} × {img.height}</td><td>{img.crs}</td><td>{img.resolution_x?.toFixed(4)} × {img.resolution_y?.toFixed(4)} {img.resolution_unit}</td><td>{formatBytes(img.file_size_bytes)}</td><td><span className="validated"><i/> Validada</span></td>
            </tr>)}</tbody></table></div> : <div className="empty-state">Nenhuma imagem importada neste projeto.</div>}
        </section>
        <footer>GeoRoof AI · MVP 0.1.0 · Dados geoespaciais com rastreabilidade</footer>
      </main>
    </div>
  )
}
