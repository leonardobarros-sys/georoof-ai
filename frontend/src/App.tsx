import { useEffect, useMemo, useState } from 'react'
import { MapPinned, Images, CheckCircle2, AlertCircle, Layers3 } from 'lucide-react'
import type { Project, ProjectPayload, ProjectUpdatePayload, ImageAsset } from './types'
import {
  checkHealth,
  fetchProjects,
  createProject,
  updateProject,
  deleteProject,
  fetchImages,
  uploadImage,
  updateImage,
  deleteImage,
  formatBytes,
} from './services/api'
import { Sidebar } from './components/Sidebar'
import { ProjectSelector } from './components/ProjectSelector'
import { MapView } from './components/MapView'
import { ImageMetadataPanel } from './components/ImageMetadataPanel'
import { ImageLibraryTable } from './components/ImageLibraryTable'

export default function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [images, setImages] = useState<ImageAsset[]>([])
  const [selectedProject, setSelectedProject] = useState('')
  const [selectedImage, setSelectedImage] = useState<ImageAsset | null>(null)
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [apiStatus, setApiStatus] = useState<'checking' | 'online' | 'offline'>('checking')

  const currentProject = projects.find(p => p.id === selectedProject)
  const totalSize = useMemo(
    () => images.reduce((sum, image) => sum + image.file_size_bytes, 0),
    [images]
  )

  async function loadProjectsList(preferredId?: string) {
    const data = await fetchProjects()
    setProjects(data)
    if (preferredId) {
      setSelectedProject(preferredId)
    } else if (!selectedProject && data.length) {
      setSelectedProject(data[0].id)
    } else if (selectedProject && !data.some(p => p.id === selectedProject)) {
      setSelectedProject(data[0]?.id ?? '')
    }
  }

  async function loadImagesList(projectId = selectedProject, keepImageId?: string) {
    if (!projectId) {
      setImages([])
      setSelectedImage(null)
      return
    }
    const data = await fetchImages(projectId)
    setImages(data)
    if (keepImageId) {
      const found = data.find(item => item.id === keepImageId)
      setSelectedImage(found ?? data[0] ?? null)
    } else {
      setSelectedImage(data[0] ?? null)
    }
  }

  useEffect(() => {
    loadProjectsList().catch((e: unknown) =>
      setError(e instanceof Error ? e.message : 'Erro ao carregar projetos.')
    )
  }, [])

  useEffect(() => {
    loadImagesList(selectedProject).catch((e: unknown) =>
      setError(e instanceof Error ? e.message : 'Erro ao carregar imagens.')
    )
  }, [selectedProject])

  useEffect(() => {
    let active = true

    async function pollApi() {
      try {
        const ok = await checkHealth()
        if (active) setApiStatus(ok ? 'online' : 'offline')
      } catch {
        if (active) setApiStatus('offline')
      }
    }

    void pollApi()
    const interval = window.setInterval(pollApi, 10000)
    return () => {
      active = false
      window.clearInterval(interval)
    }
  }, [])

  async function handleCreateProject(payload: ProjectPayload) {
    setError('')
    setMessage('')
    try {
      const created = await createProject(payload)
      await loadProjectsList(created.id)
      setMessage('Projeto criado com sucesso.')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Erro ao criar projeto.')
    }
  }

  async function handleUpdateProject(projectId: string, payload: ProjectUpdatePayload) {
    setError('')
    setMessage('')
    try {
      const updated = await updateProject(projectId, payload)
      await loadProjectsList(updated.id)
      setMessage('Projeto atualizado com sucesso.')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Erro ao atualizar projeto.')
    }
  }

  async function handleDeleteProject(projectId: string) {
    setError('')
    setMessage('')
    try {
      await deleteProject(projectId)
      const remaining = projects.filter(p => p.id !== projectId)
      setProjects(remaining)
      const nextId = remaining[0]?.id ?? ''
      setSelectedProject(nextId)
      if (!nextId) {
        setImages([])
        setSelectedImage(null)
      }
      setMessage('Projeto e arquivos associados excluídos com sucesso.')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Erro ao excluir projeto.')
    }
  }

  async function handleUploadFile(file: File, acquisitionDate?: string) {
    if (!selectedProject) return
    setLoading(true)
    setError('')
    setMessage('')
    try {
      const created = await uploadImage(selectedProject, file, acquisitionDate)
      await loadImagesList(selectedProject, created.id)
      setMessage(`Imagem ${file.name} importada e validada com sucesso.`)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Falha no envio da imagem.')
    } finally {
      setLoading(false)
    }
  }

  async function handleUpdateAcquisitionDate(imageId: string, acquisitionDate: string | null) {
    setError('')
    setMessage('')
    try {
      const updated = await updateImage(imageId, { acquisition_date: acquisitionDate })
      setImages(prev => prev.map(img => (img.id === updated.id ? updated : img)))
      setSelectedImage(updated)
      setMessage('Data de aquisição atualizada com sucesso.')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Erro ao atualizar data da imagem.')
    }
  }

  async function handleDeleteImage(image: ImageAsset) {
    const confirmed = window.confirm(
      `Tem certeza que deseja excluir a imagem "${image.original_filename}" do banco e do armazenamento?`
    )
    if (!confirmed) return
    setError('')
    setMessage('')
    try {
      await deleteImage(image.id)
      await loadImagesList(selectedProject)
      setMessage(`Imagem "${image.original_filename}" excluída com sucesso.`)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Erro ao excluir imagem.')
    }
  }

  return (
    <div className="app-shell">
      <Sidebar />

      <main className="main">
        <header className="topbar">
          <div>
            <span className="eyebrow">PLATAFORMA / INGESTÃO</span>
            <h1>Central de imagens</h1>
          </div>
          <div className="top-actions">
            <span
              className={
                apiStatus === 'online' ? 'online' : apiStatus === 'offline' ? 'offline' : ''
              }
            >
              <i />{' '}
              {apiStatus === 'online'
                ? 'API conectada'
                : apiStatus === 'offline'
                  ? 'API indisponível'
                  : 'Verificando API'}
            </span>
          </div>
        </header>

        {error && (
          <div className="notice error">
            <AlertCircle size={18} />
            {error}
          </div>
        )}
        {message && (
          <div className="notice success">
            <CheckCircle2 size={18} />
            {message}
          </div>
        )}

        <ProjectSelector
          projects={projects}
          selectedProject={selectedProject}
          loading={loading}
          onSelectProject={setSelectedProject}
          onCreateProject={handleCreateProject}
          onUpdateProject={handleUpdateProject}
          onDeleteProject={handleDeleteProject}
          onUploadFile={handleUploadFile}
        />

        <section className="stats">
          <div className="stat-card">
            <div className="stat-icon blue">
              <Images size={19} />
            </div>
            <div>
              <small>IMAGENS IMPORTADAS</small>
              <strong>{images.length}</strong>
            </div>
          </div>
          <div className="stat-card">
            <div className="stat-icon purple">
              <MapPinned size={19} />
            </div>
            <div>
              <small>PROJETO ATIVO</small>
              <strong className="stat-project">{currentProject?.name ?? 'Nenhum'}</strong>
            </div>
          </div>
          <div className="stat-card">
            <div className="stat-icon green">
              <Layers3 size={19} />
            </div>
            <div>
              <small>ARMAZENAMENTO NO PROJETO</small>
              <strong>{formatBytes(totalSize)}</strong>
            </div>
          </div>
        </section>

        <section className="content-grid">
          <MapView selectedImage={selectedImage} />
          <ImageMetadataPanel
            selectedImage={selectedImage}
            onUpdateAcquisitionDate={handleUpdateAcquisitionDate}
            onDeleteImage={handleDeleteImage}
          />
        </section>

        <ImageLibraryTable
          images={images}
          selectedImage={selectedImage}
          onSelectImage={setSelectedImage}
          onDeleteImage={handleDeleteImage}
        />

        <footer>GeoRoof AI · v0.2.0 · Dados geoespaciais com rastreabilidade</footer>
      </main>
    </div>
  )
}
