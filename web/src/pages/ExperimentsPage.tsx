import { EmptyState } from '../components/EmptyState'

export function ExperimentsPage() {
  return (
    <>
      <header className="page-header">
        <div>
          <p className="eyebrow">EXPERIMENTS</p>
          <h1>隔离试验</h1>
          <p className="page-description">配置基线与防护试验，并追踪每次独立运行。</p>
        </div>
      </header>
      <EmptyState
        title="暂无试验"
        description="试验编排 API 接入后，这里将提供用例选择、版本固定、运行进度和失败阶段信息。"
      />
    </>
  )
}
