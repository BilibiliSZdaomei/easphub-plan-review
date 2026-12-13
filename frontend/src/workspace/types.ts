import type { ReviewCounts } from '../plan/workflow'

export type BatchSummary = {
  id: string
  owner: string
  title: string
  number: string
  warehouse: string
  warehouse_name: string
  period: string
  period_info?: { label: string; start: string }
  current_id: string
  state: string
  version: number
  revision: number
  updated_at: string
  reviewer_id: string | null
  reviewer_name: string | null
  has_release: boolean
  stage_seconds: number | null
  queue_seconds: number | null
  summary: ReviewCounts & { attention: number }
}
export type Warehouse = { code: string; name: string; market: string }
