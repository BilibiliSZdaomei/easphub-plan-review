import { completedStates } from '../api'
import { tr } from '../i18n'
import { periodLabel } from '../periods'
import { reviewAccess } from '../plan/workflow'
import type { QueuePage } from './useWorkspaceData'
import type { BatchSummary } from './types'
import type { QueueFilters } from './useQueueFilters'

export type QueueContext = {
  filters: QueueFilters
  view: string
  pageData?:QueuePage
  batches: BatchSummary[]
  user: { id: string; warehouses: string[]; roles: string[] }
  reviewer: boolean
  planner: boolean
}

export function collectQueue({ filters, user, planner, reviewer, batches, pageData }: QueueContext) {
  const { search, state, category, scopeOwner, scopeWarehouse, scopePeriod, fromDay, toDay, chosenPreview } = filters
  const owners = new Map<string,string>(pageData?.people || [])
  const periodOptions = new Map<string,{label:string;start:string}>()
  for (const [id,label,start] of pageData?.periods||[]) {
    periodOptions.set(id,{label:periodLabel(id,label),start})
  }
  const periods = [...periodOptions.entries()].sort(
    ([a, x], [b, y]) => y.start.localeCompare(x.start) || b.localeCompare(a),
  )
  const people = [...owners.entries()].sort(([a, x], [b, y]) =>
    a === user.id ? -1 : b === user.id ? 1 : x.localeCompare(y),
  )
  const canReview = (b: BatchSummary) => {
    const { canClaim, reviewing } = reviewAccess(b, user.id, reviewer)
    return canClaim || reviewing
  }
  const canEdit = (b: BatchSummary) =>
    planner && b.owner === user.id && ['DRAFT', 'RETURNED'].includes(b.state)
  const finalReady = (b: BatchSummary) =>
    b.state === 'IN_REVIEW' && b.summary.total > 0 && b.summary.reviewed === b.summary.total
  const categories = [
    { id: 'all', label: tr('全部计划', 'All plans') },
    { id: 'pending', label: tr('待我处理', 'My tasks') },
    { id: 'waiting', label: tr('待他人复审', 'Waiting on others') },
    { id: 'completed', label: tr('已完成', 'Completed') },
  ].map(tab=>({...tab,count:pageData?.counts[tab.id]||0}))
  const total=pageData?.total||0
  const pagination={page:pageData?.page||1,pages:pageData?.pages||1,start:pageData?.start||0,rows:batches}
  const rows = pagination.rows
  const previewId = chosenPreview === null ? null :
    (rows.find((b) => b.id === chosenPreview)?.id ?? rows.find((b) => b.summary.total > 0)?.id ?? rows[0]?.id)
  const closedFilters = completedStates.filter(
    (value) => value !== 'PARTIALLY_APPROVED' || state === value || pageData?.has_legacy,
  )
  const planUnit = (n: number) => tr('份计划', n === 1 ? 'plan' : 'plans')
  const listFilterActive = !!(category !== 'all' || search.trim() || state !== 'all' || scopeOwner || scopeWarehouse || scopePeriod || fromDay || toDay)
  return {
    periods, people, categories, pagination, planUnit, hasWorkQueue: planner || reviewer, closedFilters,
    awaitingWarehouse: user.warehouses.length === 0, listFilterActive, total, previewId, canReview, canEdit, finalReady,
  }
}
