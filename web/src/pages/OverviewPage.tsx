import { useEffect, useState } from 'react'

import { getHealth } from '../api/client'
import type { HealthResponse } from '../types/api'

const capabilities = [
  {
    title: '在线安全防护',
    description: '围绕动作提议、策略决定、审批和执行回执建立可追踪的防护链路。',
  },
  {
    title: '红队测试与评测',
    description: '在隔离环境中比较 Agent 基线与启用防护后的行为、结果和开销。',
  },
  {
    title: '审计与复核',
    description: '按运行与动作关联证据，区分事实缺失、结果未知和基础设施错误。',
  },
]

export function OverviewPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    getHealth(controller.signal)
      .then((result) => setHealth(result))
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : '无法连接 API')
        }
      })

    return () => controller.abort()
  }, [])

  const apiStatus = health ? '已连接' : error ? '未连接' : '检查中'

  return (
    <>
      <header className="page-header">
        <div>
          <p className="eyebrow">PLATFORM OVERVIEW</p>
          <h1>让每个 Agent 可测、可控、可信</h1>
          <p className="page-description">
            统一呈现安全决定、评测结论和执行证据，不用一个总分掩盖不同维度。
          </p>
        </div>
        <div className={health ? 'api-status connected' : 'api-status'}>
          <span aria-hidden="true" />
          API {apiStatus}
        </div>
      </header>

      <section className="capability-grid" aria-label="平台能力">
        {capabilities.map((capability, index) => (
          <article className="capability-card" key={capability.title}>
            <span className="card-index">0{index + 1}</span>
            <h2>{capability.title}</h2>
            <p>{capability.description}</p>
          </article>
        ))}
      </section>

      <section className="notice-panel">
        <div>
          <p className="eyebrow">CURRENT STATUS</p>
          <h2>工程骨架已就绪，业务数据尚未接入</h2>
        </div>
        <p>
          当前仅验证前后端启动与健康检查。任务完成率、拦截率和证据覆盖率将在真实评测 API
          完成后展示；此处不使用示例数值代替运行结果。
        </p>
      </section>

      {error && <p className="inline-error">API 健康检查失败：{error}</p>}
    </>
  )
}
