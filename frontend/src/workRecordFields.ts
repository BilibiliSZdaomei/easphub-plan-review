import { tr } from './i18n'
import type { ReadyRound, ReviewReport } from './reviewReport'

export type WorkRole = 'planner' | 'reviewer' | 'combined'
export type WorkScope = 'me' | 'team'
export type Volume = {
  rows: number
  matched: number
  partial: boolean
  sea: string | null
  air: string | null
  total: string | null
}
export type CountMap = Record<string, number>
export type FirstRoundCounts = {
  released: number
  not_released: number
  pending: number
  unknown: number
  exceptions: number
}
export type FirstRoundReport = {
  total: FirstRoundCounts
  plans: (FirstRoundCounts & { batch: string; number: string; title: string })[]
}
export type WorkRow = {
  warehouse: string
  standard: string
  batch: string
  title: string
  number: string
  period: string
  market: string
  version: string
  seq: number
  code: string
  name: string
  local: string
  material: string
  tags: string[]
  at: string
  as_of: string
  actor: string
  status: string
  note: string
  kind: string
  event: string
  missing: boolean
}
type Person = { id: string; name: string }
type Queue = {
  batch: string
  title: string
  version: string
  seq: number
  kind: string
  at: string
  count: number
}
type Handoff = {
  batch: string
  title: string
  version: string
  seq: number
  at: string
  from: string
  to: string
  from_name: string
  to_name: string
  reviewed: number | null
  pending: number | null
}
export type WorkReport = {
  ready: ReadyRound[]
  quality: {
    key: string
    warehouse: string
    standard: string
    band: string
    rows: number
    references: number
    gaps: number
    missing: number
    unexplained: number
  }[]
  wait: {
    version: string
    warehouse: string
    number: string
    phase: string
    seconds: number | null
    count: number
  }[]
  reasons: [string, number][]
  counts: CountMap
  first_round: FirstRoundReport
  can_fill: boolean
  volume: Record<string, Volume>
  distribution: Record<'local' | 'material' | 'tags', CountMap>
  trend: Record<string, CountMap>
  markets: Record<string, CountMap>
  members: (Person & { lines: number })[]
  options: { local: string[]; material: string[]; people: Person[] }
  transfers: Handoff[]
  frequent: { code: string; name: string; count: number }[]
  oldest: Queue[]
  visits: { count: number; from: string; to: string }
  detail: { page: number; pages: number; total: number; rows: WorkRow[] }
}
export type WorkResponse = WorkReport | (Pick<WorkReport, 'ready' | 'options'> & { efficiency: ReviewReport })
const copy: Record<string, [string, string]> = {
  without_reason: ['例外放行未写理由', 'Release exceptions without a reason'],
  quality: ['工作明细', 'Work details'],
  unknown_first: ['首轮未知', 'First result unknown'],
  source_gap: ['缺价格或体积', 'Price or volume gap'],
  involved: ['涉及物料行', 'Submitted or reviewed lines'],
  submitted: ['全部提交记录', 'All submissions'],
  first: ['首次提交', 'First submissions'],
  resubmitted: ['重新提交', 'Resubmissions'],
  first_closed: ['首轮已有结果', 'First-round outcome recorded'],
  first_released: ['首轮放行（含例外）', 'First-round releases incl. exceptions'],
  first_not_released: ['首轮未放行', 'Not released in first round'],
  first_exception: ['首轮例外放行', 'First-round exceptions'],
  awaiting: ['首轮待出结果', 'First-round outcome pending'],
  fix: ['待修改', 'Awaiting revision'],
  pending: ['待复审', 'Awaiting review'],
  released: ['已放行', 'Released'],
  returned: ['退回修改记录', 'Returned for revision'],
  review: ['已复审', 'Reviewed'],
  approved: ['批准（含例外）', 'Approved incl. exceptions'],
  regular: ['常规批准', 'Standard approvals'],
  exception: ['例外批准', 'Exception approvals'],
  rejected: ['不批准', 'Declined'],
  note: ['批注记录', 'Notes saved'],
  annotated: ['有批注的物料行', 'Lines with notes'],
  missing: ['缺包装体积', 'Missing packed volume'],
  local: ['本地 ABC', 'Local ABC'],
  material: ['物料分类 ABC', 'Material ABC'],
  tags: ['物料类别', 'Material tags'],
  ordinary: ['普通件（未标记）', 'Untagged parts'],
  maintenance: ['保养件', 'Maintenance'],
  fluids: ['油液', 'Fluids'],
  manual: ['用品精品', 'Accessories'],
  small: ['小件', 'Small parts'],
  dangerous: ['危包', 'Dangerous goods'],
  no_stock: ['不备货', 'Non-stock'],
  __blank__: ['未分类', 'Unclassified'],
  AWAITING: ['本轮待出结果', 'Round outcome pending'],
  NOT_RELEASED: ['本轮未放行', 'Not released this round'],
  APPROVED: ['批准', 'Approved'],
  BATCH_APPROVED: ['批量批准', 'Batch approved'],
  EXCEPTION_APPROVED: ['例外批准', 'Exception approved'],
  REJECTED: ['不批准', 'Declined'],
  RETURNED: ['退回修改', 'Returned'],
  APPROVAL_UNSPECIFIED: ['批准类型未记录', 'Approval type unrecorded'],
  UNKNOWN: ['历史结果不详', 'Outcome unrecorded'],
}
export function label(key: string) {
  return copy[key] ? tr(...copy[key]) : key
}
export const tagKeys = ['maintenance', 'fluids', 'manual', 'small', 'dangerous', 'no_stock']
export const metrics: Record<WorkRole, string[]> = {
  planner: [
    'submitted',
    'first',
    'resubmitted',
    'first_closed',
    'first_released',
    'first_not_released',
    'first_exception',
    'awaiting',
    'released',
    'returned',
    'fix',
    'pending',
    'missing',
    'quality',
    'unknown_first',
    'without_reason',
    'source_gap',
  ],
  reviewer: [
    'first_exception',
    'review',
    'regular',
    'exception',
    'rejected',
    'approved',
    'released',
    'pending',
    'note',
    'annotated',
    'missing',
    'quality',
    'unknown_first',
    'without_reason',
    'source_gap',
  ],
  combined: [
    'involved',
    'first',
    'resubmitted',
    'review',
    'released',
    'regular',
    'exception',
    'rejected',
    'returned',
    'fix',
    'pending',
    'note',
    'missing',
    'quality',
    'unknown_first',
    'without_reason',
    'source_gap',
    'first_exception',
  ],
}
export type Range = 'week' | 'month' | 'quarter' | 'custom'
export function dateSpan(preset: Exclude<Range, 'custom'>, offset = 0) {
  const today = new Date(),
    start = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()))
  if (preset === 'week') start.setUTCDate(start.getUTCDate() - ((start.getUTCDay() + 6) % 7) + 7 * offset)
  else {
    start.setUTCDate(1)
    if (preset === 'quarter') start.setUTCMonth(3 * Math.floor(start.getUTCMonth() / 3))
    start.setUTCMonth(start.getUTCMonth() + offset * (preset === 'quarter' ? 3 : 1))
  }
  const end = new Date(start)
  if (preset === 'week') end.setUTCDate(end.getUTCDate() + 6)
  else {
    end.setUTCMonth(end.getUTCMonth() + (preset === 'quarter' ? 3 : 1))
    end.setUTCDate(0)
  }
  return { start: start.toISOString().slice(0, 10), end: end.toISOString().slice(0, 10) }
}
