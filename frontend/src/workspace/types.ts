import type { OrderSummary } from '../orders/orderTypes'
import type { ReviewCounts } from '../plan/workflow'

export type BatchSummary = {
  id: string
  owner: string
  owner_name: string
  can_delete: boolean
  can_rename: boolean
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
  orders?: OrderSummary
  review_nudge?: { at: string | null; smtp: boolean }
  first_release?: { released: number; known: number }
  stage_seconds: number | null
  queue_seconds: number | null
  summary: ReviewCounts & { attention: number; return_requested?: number }
}
export type Warehouse = { code: string; name: string; market: string; market_name?: string }
