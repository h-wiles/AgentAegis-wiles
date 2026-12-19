import type { HealthResponse } from '../types/api'

export async function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const response = await fetch('/api/health', { signal })

  if (!response.ok) {
    throw new Error(`API 返回 ${response.status}`)
  }

  return (await response.json()) as HealthResponse
}
