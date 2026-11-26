import { Satellite, Layers3 } from 'lucide-react'

export function Sidebar() {
  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-icon">
          <Satellite size={23} />
        </div>
        <div>
          <strong>
            GeoRoof <span>AI</span>
          </strong>
          <small>INTELIGÊNCIA GEOESPACIAL</small>
        </div>
      </div>
      <div className="nav-label">WORKSPACE</div>
      <div className="nav-item active">
        <Layers3 size={18} /> Imagens e projetos
      </div>
      <div className="sidebar-bottom">
        <div className="status-dot" /> <span>Ambiente de desenvolvimento</span>
        <small>Versão 0.1.5</small>
      </div>
    </aside>
  )
}
