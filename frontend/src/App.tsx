import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { MapPinned, Images, CheckCircle2, AlertCircle, Layers3 } from 'lucide-react'
import type {
  Project,
  ProjectPayload,
  ProjectUpdatePayload,
  ImageAsset,
  ProcessingJob,
  DetectionRun,
  DetectionRunParams,
  FootprintPolygon,
  RoofFeature,
  RoofPolygonUpdatePayload,
} from './types'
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
  fetchJobs,
  cancelJob,
  triggerRoofDetection,
  fetchImageDetections,
  fetchDetectionRoofs,
  createManualRoof,
  updateRoofPolygon,
  deleteRoofPolygon,
  formatBytes,
} from './services/api'
import { Sidebar } from './components/Sidebar'
import { ProjectSelector } from './components/ProjectSelector'
import { ProcessingQueuePanel } from './components/ProcessingQueuePanel'
import { MapView } from './components/MapView'
import { ImageMetadataPanel } from './components/ImageMetadataPanel'
import { ImageLibraryTable } from './components/ImageLibraryTable'
import { RoofDetectionModal } from './components/RoofDetectionModal'
import { RoofInspectorPanel } from './components/RoofInspectorPanel'

export default function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [images, setImages] = useState<ImageAsset[]>([])
  const [jobs, setJobs] = useState<ProcessingJob[]>([])
  const [selectedProject, setSelectedProject] = useState('')
  const [selectedImage, setSelectedImage] = useState<ImageAsset | null>(null)
  const [detections, setDetections] = useState<DetectionRun[]>([])
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)
  const [roofs, setRoofs] = useState<RoofFeature[]>([])
  const [selectedRoofId, setSelectedRoofId] = useState<string | null>(null)
  const [analysisAoi, setAnalysisAoi] = useState<FootprintPolygon | null>(null)
  const [detectModalOpen, setDetectModalOpen] = useState(false)
  const [editingRoofId, setEditingRoofId] = useState<string | null>(null)
  const [editDirty, setEditDirty] = useState(false)
  const [savingEdit, setSavingEdit] = useState(false)
  const [rasterRefreshKey, setRasterRefreshKey] = useState(0)
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [apiStatus, setApiStatus] = useState<'checking' | 'online' | 'offline'>('checking')

  const prevActiveJobIdsRef = useRef<Set<string>>(new Set())
  const selectedImageIdRef = useRef<string | undefined>(undefined)
  const getEditedGeometryRef = useRef<(() => FootprintPolygon | null) | null>(null)

  useEffect(() => {
    selectedImageIdRef.current = selectedImage?.id
  }, [selectedImage])

  const currentProject = projects.find(p => p.id === selectedProject)
  const totalSize = useMemo(
    () => images.reduce((sum, image) => sum + image.file_size_bytes, 0),
    [images]
  )
  const hasActiveJobs = useMemo(
    () => jobs.some(job => job.status === 'queued' || job.status === 'running'),
    [jobs]
  )
  const activeRun = useMemo(
    () => detections.find(run => run.id === selectedRunId) ?? null,
    [detections, selectedRunId]
  )
  const selectedRoof = useMemo(
    () => roofs.find(feature => feature.properties.id === selectedRoofId) ?? null,
    [roofs, selectedRoofId]
  )

  const loadProjectsList = useCallback(async (preferredId?: string) => {
    const data = await fetchProjects()
    setProjects(data)
    setSelectedProject(prev => {
      if (preferredId) return preferredId
      if (!prev && data.length) return data[0].id
      if (prev && !data.some(p => p.id === prev)) return data[0]?.id ?? ''
      return prev
    })
  }, [])

  const loadImagesList = useCallback(async (projectId: string, keepImageId?: string) => {
    if (!projectId) {
      setImages([])
      setSelectedImage(null)
      return
    }
    const data = await fetchImages(projectId)
    setImages(data)
    const targetId = keepImageId ?? selectedImageIdRef.current
    if (targetId) {
      const found = data.find(item => item.id === targetId)
      setSelectedImage(found ?? data[0] ?? null)
    } else {
      setSelectedImage(data[0] ?? null)
    }
  }, [])

  const loadRoofsForRun = useCallback(async (runId: string | null) => {
    if (!runId) {
      setRoofs([])
      setSelectedRoofId(null)
      setEditingRoofId(null)
      setEditDirty(false)
      return
    }
    const collection = await fetchDetectionRoofs(runId, { includeRejected: true })
    setRoofs(collection.features)
    setSelectedRoofId(prev =>
      prev && collection.features.some(f => f.properties.id === prev) ? prev : null
    )
  }, [])

  const loadDetectionsForImage = useCallback(
    async (imageId: string | undefined, preferredRunId?: string): Promise<string | null> => {
      if (!imageId) {
        setDetections([])
        setSelectedRunId(null)
        setRoofs([])
        setSelectedRoofId(null)
        setEditingRoofId(null)
        setEditDirty(false)
        return null
      }
      const data = await fetchImageDetections(imageId)
      setDetections(data)
      const nextRun =
        (preferredRunId ? data.find(run => run.id === preferredRunId) : undefined) ??
        data.find(run => run.status === 'completed') ??
        data[0] ??
        null
      const nextRunId = nextRun?.id ?? null
      setSelectedRunId(nextRunId)
      return nextRunId
    },
    []
  )

  const refreshDetectionCounts = useCallback(async (imageId: string | undefined) => {
    if (!imageId) return
    try {
      const data = await fetchImageDetections(imageId)
      setDetections(data)
    } catch {
      // Ignore transient refresh errors
    }
  }, [])

  const loadJobsList = useCallback(
    async (projectId: string) => {
      if (!projectId) {
        setJobs([])
        prevActiveJobIdsRef.current = new Set()
        return
      }
      const data = await fetchJobs({ projectId, limit: 20 })
      setJobs(data)

      const nowActive = new Set(
        data.filter(j => j.status === 'queued' || j.status === 'running').map(j => j.id)
      )
      const finishedJobs = data.filter(
        j => prevActiveJobIdsRef.current.has(j.id) && j.status === 'completed'
      )
      prevActiveJobIdsRef.current = nowActive

      if (finishedJobs.length > 0) {
        const finishedCog = finishedJobs.some(j => j.job_type !== 'roof_detection')
        if (finishedCog) {
          await loadImagesList(projectId, selectedImageIdRef.current)
          setRasterRefreshKey(k => k + 1)
        }

        const finishedDetection = finishedJobs.find(j => j.job_type === 'roof_detection')
        if (finishedDetection) {
          const currentImgId = selectedImageIdRef.current
          if (currentImgId && (!finishedDetection.image_id || finishedDetection.image_id === currentImgId)) {
            const summary = finishedDetection.result_summary as
              | { run_id?: string; total_roofs?: number }
              | null
            const summaryRunId = typeof summary?.run_id === 'string' ? summary.run_id : undefined
            const resolvedRunId = await loadDetectionsForImage(currentImgId, summaryRunId)
            await loadRoofsForRun(resolvedRunId)
            if (summary && typeof summary.total_roofs === 'number') {
              setMessage(
                `Detecção de telhados concluída: ${summary.total_roofs} telhado(s) identificado(s).`
              )
            } else {
              setMessage('Detecção de telhados concluída com sucesso.')
            }
          }
        }
      }
    },
    [loadImagesList, loadDetectionsForImage, loadRoofsForRun]
  )

  useEffect(() => {
    loadProjectsList().catch((e: unknown) =>
      setError(e instanceof Error ? e.message : 'Erro ao carregar projetos.')
    )
  }, [loadProjectsList])

  useEffect(() => {
    prevActiveJobIdsRef.current = new Set()
    loadImagesList(selectedProject).catch((e: unknown) =>
      setError(e instanceof Error ? e.message : 'Erro ao carregar imagens.')
    )
    loadJobsList(selectedProject).catch(() => {
      // Ignore transient queue polling errors
    })
  }, [selectedProject, loadImagesList, loadJobsList])

  useEffect(() => {
    setSelectedRoofId(null)
    setAnalysisAoi(null)
    setEditingRoofId(null)
    setEditDirty(false)
    loadDetectionsForImage(selectedImage?.id).catch(() => {
      setDetections([])
      setSelectedRunId(null)
      setRoofs([])
    })
  }, [selectedImage?.id, loadDetectionsForImage])

  useEffect(() => {
    setSelectedRoofId(null)
    setEditingRoofId(null)
    setEditDirty(false)
    loadRoofsForRun(selectedRunId).catch((e: unknown) => {
      setError(e instanceof Error ? e.message : 'Erro ao carregar polígonos de telhados.')
    })
  }, [selectedRunId, loadRoofsForRun])

  useEffect(() => {
    if (!selectedProject) return
    const intervalMs = hasActiveJobs ? 2000 : 15000
    const timer = window.setInterval(() => {
      loadJobsList(selectedProject).catch(() => {
        // Ignore transient polling errors
      })
    }, intervalMs)
    return () => window.clearInterval(timer)
  }, [selectedProject, hasActiveJobs, loadJobsList])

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
        setJobs([])
        setSelectedImage(null)
        setDetections([])
        setSelectedRunId(null)
        setRoofs([])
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
      await loadJobsList(selectedProject)
      setMessage(
        `Imagem ${file.name} importada. Preparação COG e pirâmides enfileiradas em segundo plano.`
      )
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Falha no envio da imagem.')
    } finally {
      setLoading(false)
    }
  }

  async function handleCancelJob(jobId: string) {
    setError('')
    try {
      await cancelJob(jobId)
      await loadJobsList(selectedProject)
      setMessage('Job cancelado com sucesso.')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Erro ao cancelar job.')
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
      await loadJobsList(selectedProject)
      setMessage(`Imagem "${image.original_filename}" excluída com sucesso.`)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Erro ao excluir imagem.')
    }
  }

  async function handleStartDetection(params: DetectionRunParams) {
    if (!selectedImage) return
    setError('')
    setMessage('')
    const result = await triggerRoofDetection(selectedImage.id, params)
    await loadDetectionsForImage(selectedImage.id, result.run.id)
    await loadJobsList(selectedProject)
    setMessage(
      result.warning
        ? `Detecção enfileirada em segundo plano. Aviso: ${result.warning}`
        : `Detecção de telhados enfileirada para "${selectedImage.original_filename}". Acompanhe o progresso na fila.`
    )
  }

  async function handleCreateManualRoof(geometry: FootprintPolygon) {
    if (!selectedRunId) return
    setError('')
    setMessage('')
    try {
      const created = await createManualRoof(selectedRunId, {
        geometry,
        review_status: 'approved',
      })
      setRoofs(prev => [created, ...prev])
      setSelectedRoofId(created.properties.id)
      await refreshDetectionCounts(selectedImage?.id)
      setMessage(
        `Telhado manual cadastrado (${created.properties.area_m2.toFixed(1)} m²).`
      )
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Erro ao cadastrar telhado manual.')
    }
  }

  async function handleUpdateRoof(roofId: string, payload: RoofPolygonUpdatePayload) {
    setError('')
    setMessage('')
    try {
      const updated = await updateRoofPolygon(roofId, payload)
      setRoofs(prev => prev.map(item => (item.properties.id === roofId ? updated : item)))
      await refreshDetectionCounts(selectedImage?.id)
      if (payload.geometry) {
        setMessage(
          `Contorno atualizado (${updated.properties.area_m2.toFixed(1)} m² · ${updated.properties.perimeter_m.toFixed(1)} m).`
        )
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Erro ao atualizar telhado.')
    }
  }

  async function handleDeleteRoof(roofId: string) {
    setError('')
    setMessage('')
    try {
      await deleteRoofPolygon(roofId)
      setRoofs(prev => prev.filter(item => item.properties.id !== roofId))
      if (selectedRoofId === roofId) setSelectedRoofId(null)
      if (editingRoofId === roofId) {
        setEditingRoofId(null)
        setEditDirty(false)
      }
      await refreshDetectionCounts(selectedImage?.id)
      setMessage('Polígono de telhado excluído com sucesso.')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Erro ao excluir telhado.')
    }
  }

  function handleStartEditRoof(roofId: string) {
    setSelectedRoofId(roofId)
    setEditingRoofId(roofId)
    setEditDirty(false)
  }

  function handleCancelEditRoof() {
    setEditingRoofId(null)
    setEditDirty(false)
  }

  async function handleSaveEditRoof() {
    if (!editingRoofId) return
    const geometry = getEditedGeometryRef.current?.()
    if (!geometry) {
      setError('Não foi possível ler o contorno editado do mapa.')
      return
    }
    setSavingEdit(true)
    try {
      await handleUpdateRoof(editingRoofId, { geometry })
      setEditingRoofId(null)
      setEditDirty(false)
    } finally {
      setSavingEdit(false)
    }
  }

  return (
    <div className="app-shell">
      <Sidebar />

      <main className="main">
        <header className="topbar">
          <div>
            <span className="eyebrow">PLATAFORMA / INGESTÃO & IA</span>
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

        <ProcessingQueuePanel
          jobs={jobs}
          onRefresh={() => void loadJobsList(selectedProject)}
          onCancelJob={handleCancelJob}
        />

        <section className="content-grid">
          <MapView
            selectedImage={selectedImage}
            refreshKey={rasterRefreshKey}
            detections={detections}
            selectedRunId={selectedRunId}
            onSelectRun={setSelectedRunId}
            roofs={roofs}
            selectedRoofId={selectedRoofId}
            onSelectRoof={setSelectedRoofId}
            editingRoofId={editingRoofId}
            editDirty={editDirty}
            savingEdit={savingEdit}
            onStartEditRoof={handleStartEditRoof}
            onEditDirtyChange={setEditDirty}
            onSaveEditRoof={handleSaveEditRoof}
            onCancelEditRoof={handleCancelEditRoof}
            getEditedGeometryRef={getEditedGeometryRef}
            onOpenDetectModal={() => setDetectModalOpen(true)}
            analysisAoi={analysisAoi}
            onChangeAnalysisAoi={setAnalysisAoi}
            onCreateManualRoof={handleCreateManualRoof}
            onUpdateRoof={handleUpdateRoof}
            onDeleteRoof={handleDeleteRoof}
          />

          <div className="side-stack">
            <RoofInspectorPanel
              activeRun={activeRun}
              selectedRoof={selectedRoof}
              isEditingGeometry={editingRoofId !== null && editingRoofId === selectedRoofId}
              editDirty={editDirty}
              savingEdit={savingEdit}
              onStartEditGeometry={handleStartEditRoof}
              onSaveEditGeometry={handleSaveEditRoof}
              onCancelEditGeometry={handleCancelEditRoof}
              onUpdateRoof={handleUpdateRoof}
              onDeleteRoof={handleDeleteRoof}
              onClearSelection={() => setSelectedRoofId(null)}
            />

            <ImageMetadataPanel
              selectedImage={selectedImage}
              refreshKey={rasterRefreshKey}
              onUpdateAcquisitionDate={handleUpdateAcquisitionDate}
              onDeleteImage={handleDeleteImage}
              onOpenDetectModal={() => setDetectModalOpen(true)}
            />
          </div>
        </section>

        <ImageLibraryTable
          images={images}
          selectedImage={selectedImage}
          onSelectImage={setSelectedImage}
          onDeleteImage={handleDeleteImage}
        />

        <footer>GeoRoof AI · v0.4.0 · Dados geoespaciais com rastreabilidade</footer>
      </main>

      <RoofDetectionModal
        open={detectModalOpen}
        image={selectedImage}
        analysisAoi={analysisAoi}
        onClose={() => setDetectModalOpen(false)}
        onStartDetection={handleStartDetection}
      />
    </div>
  )
}
