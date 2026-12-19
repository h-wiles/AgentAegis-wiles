import { EmptyState } from '../components/EmptyState'

export function ApprovalsPage() {
  return (
    <>
      <header className="page-header">
        <div>
          <p className="eyebrow">APPROVALS</p>
          <h1>动作审批</h1>
          <p className="page-description">核对主体、资源、动作参数与有效期后再提交意见。</p>
        </div>
      </header>
      <EmptyState
        title="暂无待审批动作"
        description="审批 API 接入后，这里将展示最小必要信息、审批状态及关联的安全决定。"
      />
    </>
  )
}
