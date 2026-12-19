import { NavLink, Outlet } from 'react-router-dom'

const navigation = [
  { to: '/', label: '总览', end: true },
  { to: '/experiments', label: '试验' },
  { to: '/reports', label: '报告' },
  { to: '/audit', label: '审计' },
  { to: '/approvals', label: '审批' },
]

export function AppLayout() {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <NavLink to="/" className="brand" aria-label="AgentAegis 首页">
          <span className="brand-mark">AA</span>
          <span>
            <strong>AgentAegis</strong>
            <small>Agent 安全与评测</small>
          </span>
        </NavLink>
        <nav className="navigation" aria-label="主导航">
          {navigation.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => (isActive ? 'nav-link active' : 'nav-link')}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <p className="environment">工程骨架 · v0.1.0</p>
      </aside>
      <main className="main-content">
        <Outlet />
      </main>
    </div>
  )
}
