import { EmptyState } from '../components/EmptyState'

export function ReportsPage() {
  return (
    <>
      <header className="page-header">
        <div>
          <p className="eyebrow">REPORTS</p>
          <h1>评测报告</h1>
          <p className="page-description">比较任务完成、Agent 行为、护栏效果与实际影响。</p>
        </div>
      </header>
      <EmptyState
        title="暂无可比较的报告"
        description="报告 API 接入后，这里将展示分子与分母、证据覆盖率、运行错误和版本间退化项。"
      />
    </>
  )
}
