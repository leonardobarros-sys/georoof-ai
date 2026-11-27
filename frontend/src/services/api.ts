import type {
  Project,
  ProjectPayload,
  ProjectUpdatePayload,
  ImageAsset,
  ImageUpdatePayload,
  TileJSON,
  ProcessingJob,
  DetectionRun,
  DetectionRunParams,
  DetectionTriggerResponse,
  RoofFeature,
  RoofFeatureCollection,
  RoofPolygonCreatePayload,
  RoofPolygonUpdatePayload,
} from '../types'

const rawApiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000/api'
export const API_URL = rawApiUrl.replace(/\/$/, '')

async function parseErrorMessage(response: Response, fallback: string): Promise<string> {
  try {
    const data: unknown = await response.json()
    if (data && typeof data === 'object' && 'detail' in data) {
      const detail = (data as { detail: unknown }).detail
      if (typeof detail === 'string') return detail
    }
  } catch {
    // Ignore JSON parse failures and use fallback
  }
  return fallback
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(2)} MB`
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`
}

export function formatDateInputValue(isoString: string | null): string {
  if (!isoString) return ''
  return isoString.slice(0, 10)
}

export async function checkHealth(): Promise<boolean> {
  const response = await fetch(`${API_URL}/health`, { cache: 'no-store' })
  if (!response.ok) return false
  const data = (await response.json()) as { status?: string }
  return data.status === 'ok'
}

export async function fetchProjects(): Promise<Project[]> {
  const response = await fetch(`${API_URL}/projects`)
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Não foi possível carregar os projetos.'))
  }
  return (await response.json()) as Project[]
}

export async function createProject(payload: ProjectPayload): Promise<Project> {
  const response = await fetch(`${API_URL}/projects`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Erro ao criar projeto.'))
  }
  return (await response.json()) as Project
}

export async function updateProject(
  projectId: string,
  payload: ProjectUpdatePayload
): Promise<Project> {
  const response = await fetch(`${API_URL}/projects/${projectId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Erro ao atualizar projeto.'))
  }
  return (await response.json()) as Project
}

export async function deleteProject(projectId: string): Promise<void> {
  const response = await fetch(`${API_URL}/projects/${projectId}`, {
    method: 'DELETE',
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Erro ao excluir projeto.'))
  }
}

export async function fetchImages(projectId?: string): Promise<ImageAsset[]> {
  const url = projectId
    ? `${API_URL}/images?project_id=${encodeURIComponent(projectId)}`
    : `${API_URL}/images`
  const response = await fetch(url)
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Não foi possível carregar as imagens.'))
  }
  return (await response.json()) as ImageAsset[]
}

export async function uploadImage(
  projectId: string,
  file: File,
  acquisitionDate?: string
): Promise<ImageAsset> {
  const form = new FormData()
  form.append('file', file)
  form.append('project_id', projectId)
  if (acquisitionDate && acquisitionDate.trim()) {
    form.append('acquisition_date', acquisitionDate.trim())
  }
  const response = await fetch(`${API_URL}/images/upload`, {
    method: 'POST',
    body: form,
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Falha no envio da imagem.'))
  }
  return (await response.json()) as ImageAsset
}

export async function updateImage(
  imageId: string,
  payload: ImageUpdatePayload
): Promise<ImageAsset> {
  const response = await fetch(`${API_URL}/images/${imageId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Erro ao atualizar metadados da imagem.'))
  }
  return (await response.json()) as ImageAsset
}

export async function deleteImage(imageId: string): Promise<void> {
  const response = await fetch(`${API_URL}/images/${imageId}`, {
    method: 'DELETE',
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Erro ao excluir imagem.'))
  }
}

export async function fetchTileJson(imageId: string): Promise<TileJSON> {
  const response = await fetch(`${API_URL}/images/${imageId}/tilejson.json`)
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Não foi possível carregar TileJSON da imagem.'))
  }
  return (await response.json()) as TileJSON
}

export async function fetchJobs(params?: {
  projectId?: string
  imageId?: string
  status?: string
  limit?: number
}): Promise<ProcessingJob[]> {
  const search = new URLSearchParams()
  if (params?.projectId) search.set('project_id', params.projectId)
  if (params?.imageId) search.set('image_id', params.imageId)
  if (params?.status) search.set('status', params.status)
  if (params?.limit) search.set('limit', String(params.limit))
  const qs = search.toString()
  const response = await fetch(`${API_URL}/jobs${qs ? `?${qs}` : ''}`, { cache: 'no-store' })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Não foi possível carregar a fila de jobs.'))
  }
  return (await response.json()) as ProcessingJob[]
}

export async function cancelJob(jobId: string): Promise<ProcessingJob> {
  const response = await fetch(`${API_URL}/jobs/${jobId}/cancel`, {
    method: 'POST',
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Não foi possível cancelar o job.'))
  }
  return (await response.json()) as ProcessingJob
}

export async function triggerPrepareCog(imageId: string): Promise<ProcessingJob> {
  const response = await fetch(`${API_URL}/images/${imageId}/prepare-cog`, {
    method: 'POST',
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Não foi possível enfileirar o preparo COG.'))
  }
  return (await response.json()) as ProcessingJob
}

export async function triggerRoofDetection(
  imageId: string,
  params: DetectionRunParams = {}
): Promise<DetectionTriggerResponse> {
  const response = await fetch(`${API_URL}/images/${imageId}/detect-roofs`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  })
  if (!response.ok) {
    throw new Error(
      await parseErrorMessage(response, 'Não foi possível iniciar a detecção de telhados.')
    )
  }
  return (await response.json()) as DetectionTriggerResponse
}

export async function fetchImageDetections(imageId: string): Promise<DetectionRun[]> {
  const response = await fetch(`${API_URL}/images/${imageId}/detections`, { cache: 'no-store' })
  if (!response.ok) {
    throw new Error(
      await parseErrorMessage(response, 'Não foi possível carregar o histórico de detecções.')
    )
  }
  return (await response.json()) as DetectionRun[]
}

export async function fetchDetectionRoofs(
  runId: string,
  params?: {
    bbox?: string
    minConfidence?: number
    reviewStatus?: string
    includeRejected?: boolean
  }
): Promise<RoofFeatureCollection> {
  const search = new URLSearchParams()
  if (params?.bbox) search.set('bbox', params.bbox)
  if (params?.minConfidence !== undefined) search.set('min_confidence', String(params.minConfidence))
  if (params?.reviewStatus) search.set('review_status', params.reviewStatus)
  if (params?.includeRejected !== undefined) {
    search.set('include_rejected', params.includeRejected ? 'true' : 'false')
  }
  const qs = search.toString()
  const response = await fetch(`${API_URL}/detections/${runId}/roofs${qs ? `?${qs}` : ''}`, {
    cache: 'no-store',
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Não foi possível carregar os polígonos de telhados.'))
  }
  return (await response.json()) as RoofFeatureCollection
}

export async function createManualRoof(
  runId: string,
  payload: RoofPolygonCreatePayload
): Promise<RoofFeature> {
  const response = await fetch(`${API_URL}/detections/${runId}/roofs`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Erro ao cadastrar telhado manual.'))
  }
  return (await response.json()) as RoofFeature
}

export async function updateRoofPolygon(
  roofId: string,
  payload: RoofPolygonUpdatePayload
): Promise<RoofFeature> {
  const response = await fetch(`${API_URL}/roofs/${roofId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Erro ao atualizar polígono de telhado.'))
  }
  return (await response.json()) as RoofFeature
}

export async function deleteRoofPolygon(roofId: string): Promise<void> {
  const response = await fetch(`${API_URL}/roofs/${roofId}`, {
    method: 'DELETE',
  })
  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Erro ao excluir polígono de telhado.'))
  }
}

export function getImageDownloadUrl(imageId: string): string {
  return `${API_URL}/images/${imageId}/download`
}

export function getImagePreviewUrl(imageId: string, trimCollar = true, refreshKey = 0): string {
  const suffix = refreshKey > 0 ? `&v=${refreshKey}` : ''
  return `${API_URL}/images/${imageId}/preview.png?trim_collar=${trimCollar ? 'true' : 'false'}${suffix}`
}

export function getImageTileUrlTemplate(
  imageId: string,
  trimCollar = true,
  refreshKey = 0
): string {
  const suffix = refreshKey > 0 ? `&v=${refreshKey}` : ''
  return `${API_URL}/images/${imageId}/tiles/{z}/{x}/{y}.png?trim_collar=${trimCollar ? 'true' : 'false'}${suffix}`
}
