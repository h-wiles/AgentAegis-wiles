import { EmptyState } from '../components/EmptyState'

export function AuditPage() {
  return (
    <>
      <header className="page-header">
        <div>
          <p className="eyebrow">AUDIT TRAIL</p>
          <h1>审计追踪</h1>
          <p className="page-description">从运行和动作回溯决定、审批、回执与评分证据。</p>
        </div>
      </header>
      <EmptyState
        title="暂无审计记录"
        description="证据查询 API 接入后，这里将提供动作时间线、来源冲突和证据缺口视图。"
      />
    </>
  )
}
