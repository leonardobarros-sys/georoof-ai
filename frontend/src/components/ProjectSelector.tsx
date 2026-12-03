import { useEffect, useState } from 'react'
import { Plus, Upload, RefreshCw, Trash2, Pencil, Calendar } from 'lucide-react'
import type { Project, ProjectPayload, ProjectUpdatePayload } from '../types'

type ProjectSelectorProps = {
  projects: Project[]
  selectedProject: string
  loading: boolean
  onSelectProject: (projectId: string) => void
  onCreateProject: (payload: ProjectPayload) => Promise<void>
  onUpdateProject: (projectId: string, payload: ProjectUpdatePayload) => Promise<void>
  onDeleteProject: (projectId: string) => Promise<void>
  onUploadFile: (file: File, acquisitionDate?: string) => Promise<void>
}

export function ProjectSelector({
  projects,
  selectedProject,
  loading,
  onSelectProject,
  onCreateProject,
  onUpdateProject,
  onDeleteProject,
  onUploadFile,
}: ProjectSelectorProps) {
  const [formMode, setFormMode] = useState<'closed' | 'create' | 'edit'>('closed')
  const [projectName, setProjectName] = useState('')
  const [description, setDescription] = useState('')
  const [municipality, setMunicipality] = useState('Santa Luzia')
  const [state, setState] = useState('MA')
  const [uploadAcquisitionDate, setUploadAcquisitionDate] = useState('')

  const activeProject = projects.find(p => p.id === selectedProject) ?? null

  useEffect(() => {
    if (formMode === 'edit' && activeProject) {
      setProjectName(activeProject.name)
      setDescription(activeProject.description ?? '')
      setMunicipality(activeProject.municipality ?? '')
      setState(activeProject.state ?? '')
    }
  }, [formMode, activeProject])

  function openCreateForm() {
    if (formMode === 'create') {
      setFormMode('closed')
      return
    }
    setProjectName('')
    setDescription('')
    setMunicipality('Santa Luzia')
    setState('MA')
    setFormMode('create')
  }

  function openEditForm() {
    if (!activeProject) return
    if (formMode === 'edit') {
      setFormMode('closed')
      return
    }
    setProjectName(activeProject.name)
    setDescription(activeProject.description ?? '')
    setMunicipality(activeProject.municipality ?? '')
    setState(activeProject.state ?? '')
    setFormMode('edit')
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (formMode === 'create') {
      await onCreateProject({
        name: projectName,
        description: description || null,
        municipality: municipality || null,
        state: state || null,
      })
      setProjectName('')
      setDescription('')
      setFormMode('closed')
    } else if (formMode === 'edit' && activeProject) {
      await onUpdateProject(activeProject.id, {
        name: projectName,
        description: description || null,
        municipality: municipality || null,
        state: state || null,
      })
      setFormMode('closed')
    }
  }

  async function handleDeleteCurrentProject() {
    if (!activeProject) return
    const confirmed = window.confirm(
      `Tem certeza que deseja excluir o projeto "${activeProject.name}" e todas as suas imagens armazenadas?`
    )
    if (!confirmed) return
    await onDeleteProject(activeProject.id)
    setFormMode('closed')
  }

  return (
    <>
      <section className="toolbar">
        <div className="project-select">
          <label htmlFor="project-select-input">PROJETO TERRITORIAL</label>
          <select
            id="project-select-input"
            value={selectedProject}
            onChange={e => onSelectProject(e.target.value)}
          >
            <option value="">Selecione um projeto</option>
            {projects.map(p => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>

        <button type="button" className="secondary-btn" onClick={openCreateForm}>
          <Plus size={16} /> Novo projeto
        </button>

        {activeProject && (
          <>
            <button
              type="button"
              className="secondary-btn"
              onClick={openEditForm}
              title="Editar projeto selecionado"
            >
              <Pencil size={15} /> Editar
            </button>
            <button
              type="button"
              className="danger-btn"
              onClick={handleDeleteCurrentProject}
              title="Excluir projeto selecionado"
            >
              <Trash2 size={15} /> Excluir projeto
            </button>
          </>
        )}

        <div className="upload-group">
          <div className="date-field">
            <label htmlFor="upload-acquisition-date">
              <Calendar size={11} /> DATA DA IMAGEM (OPCIONAL)
            </label>
            <input
              id="upload-acquisition-date"
              type="date"
              value={uploadAcquisitionDate}
              disabled={!selectedProject || loading}
              onChange={e => setUploadAcquisitionDate(e.target.value)}
            />
          </div>

          <label className={`primary-btn ${!selectedProject || loading ? 'disabled' : ''}`}>
            {loading ? <RefreshCw className="spin" size={17} /> : <Upload size={17} />}
            {loading ? 'Processando...' : 'Importar GeoTIFF'}
            <input
              type="file"
              accept=".tif,.tiff,image/tiff"
              disabled={!selectedProject || loading}
              onChange={e => {
                const file = e.target.files?.[0]
                if (file) {
                  void onUploadFile(file, uploadAcquisitionDate || undefined)
                }
                e.currentTarget.value = ''
              }}
              hidden
            />
          </label>
        </div>
      </section>

      {formMode !== 'closed' && (
        <form className="project-form" onSubmit={handleSubmit}>
          <div>
            <label>Nome do projeto</label>
            <input
              required
              value={projectName}
              onChange={e => setProjectName(e.target.value)}
              placeholder="Ex.: Bairro Centro — piloto"
            />
          </div>
          <div>
            <label>Descrição</label>
            <input
              value={description}
              onChange={e => setDescription(e.target.value)}
              placeholder="Opcional"
            />
          </div>
          <div>
            <label>Município</label>
            <input value={municipality} onChange={e => setMunicipality(e.target.value)} />
          </div>
          <div className="uf-field">
            <label>UF</label>
            <input
              maxLength={2}
              value={state}
              onChange={e => setState(e.target.value.toUpperCase())}
            />
          </div>
          <div className="form-actions">
            <button className="primary-btn" type="submit">
              {formMode === 'create' ? 'Salvar projeto' : 'Atualizar projeto'}
            </button>
            <button
              className="secondary-btn"
              type="button"
              onClick={() => setFormMode('closed')}
            >
              Cancelar
            </button>
          </div>
        </form>
      )}
    </>
  )
}
