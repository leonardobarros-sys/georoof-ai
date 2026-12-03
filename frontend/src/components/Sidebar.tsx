import { Satellite, Layers3, BarChart3 } from 'lucide-react'
import type { WorkspaceTab } from '../types'

type SidebarProps = {
  activeTab: WorkspaceTab
  onSelectTab: (tab: WorkspaceTab) => void
  aoisCount?: number
}

export function Sidebar({ activeTab, onSelectTab, aoisCount = 0 }: SidebarProps) {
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
      <nav className="sidebar-nav" aria-label="Navegação principal">
        <button
          type="button"
          className={`nav-item ${activeTab === 'workspace' ? 'active' : ''}`}
          aria-current={activeTab === 'workspace' ? 'page' : undefined}
          onClick={() => onSelectTab('workspace')}
        >
          <Layers3 size={18} />
          <span>Imagens e projetos</span>
        </button>
        <button
          type="button"
          className={`nav-item ${activeTab === 'analytics' ? 'active' : ''}`}
          aria-current={activeTab === 'analytics' ? 'page' : undefined}
          onClick={() => onSelectTab('analytics')}
        >
          <BarChart3 size={18} />
          <span>Análises e Área Construída</span>
          {aoisCount > 0 && <span className="nav-badge">{aoisCount}</span>}
        </button>
      </nav>
      <div className="sidebar-bottom">
        <div className="status-dot" /> <span>Ambiente de desenvolvimento</span>
        <small>Versão 0.5.0</small>
      </div>
    </aside>
  )
}
