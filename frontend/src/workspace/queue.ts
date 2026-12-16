import { completedStates, localDay, planStateLabel } from '../api'
import { tr, warehouseName } from '../i18n'
import { periodLabel } from '../periods'
import { reviewAccess } from '../plan/workflow'
import { planPage, planSearch } from './planSearch'
import type { BatchSummary } from './types'
import type { QueueFilters } from './useQueueFilters'

export type QueueContext = {
  filters: QueueFilters
  view: string
  batches: BatchSummary[]
  user: { id: string; warehouses: string[]; roles: string[] }
  reviewer: boolean
  planner: boolean
}

export function collectQueue({ filters, user, view, planner, reviewer, batches }: QueueContext) {
  const { search, state, category, scopeOwner, scopeWarehouse, scopePeriod, fromDay, toDay, chosenPreview } = filters
  const archive = (b: BatchSummary) => completedStates.includes(b.state) || b.state === 'VOID'
  const history = view === 'history'
  const base = history ? batches.filter(archive) : batches
  const owners = new Map<string, string>()
  const periodOptions = new Map<string, { label: string; start: string }>()
  for (const batch of base) {
    owners.set(batch.owner, batch.owner_name)
    if (scopeWarehouse && batch.warehouse !== scopeWarehouse) continue
    periodOptions.set(batch.period, {
      label: periodLabel(batch.period, batch.period_info?.label),
      start: batch.period_info?.start || batch.period,
    })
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
  const isPending = (b: BatchSummary) => canReview(b) || canEdit(b)
  const waiting = (b: BatchSummary) => ['SUBMITTED', 'IN_REVIEW'].includes(b.state) && !canReview(b)
  const finalReady = (b: BatchSummary) =>
    b.state === 'IN_REVIEW' && b.summary.total > 0 && b.summary.reviewed === b.summary.total
  const find = planSearch(search)
  const scoped = base.filter((b) =>
    (!scopeWarehouse || b.warehouse === scopeWarehouse) &&
    (!scopeOwner || b.owner === scopeOwner) &&
    (!scopePeriod || b.period === scopePeriod) &&
    (!fromDay || localDay(b.updated_at) >= fromDay) &&
    (!toDay || localDay(b.updated_at) <= toDay) &&
    (!search.trim() || find([b.title, b.number, b.warehouse, b.warehouse_name, warehouseName(b.warehouse_name),
      b.owner_name, b.reviewer_name, b.period, periodOptions.get(b.period)?.label, planStateLabel(b.state)])),
  )
  const byStatus = (b: BatchSummary) => {
    if (state === 'all') return true
    if (state === 'awaitingFinal') return finalReady(b)
    if (state === 'pending') return isPending(b)
    if (state === 'active') return !archive(b)
    if (state === 'completed') return completedStates.includes(b.state)
    return b.state === state
  }
  const matched = scoped.filter(byStatus)
  const categories = [
    { id: 'all', label: tr('全部计划', 'All plans'), matches: () => true },
    { id: 'pending', label: tr('待我处理', 'My tasks'), matches: isPending },
    { id: 'waiting', label: tr('待他人复审', 'Waiting on others'), matches: waiting },
    { id: 'completed', label: tr('已完成', 'Completed'), matches: (b: BatchSummary) => completedStates.includes(b.state) },
  ].map((tab) => ({ ...tab, count: matched.filter(tab.matches).length }))
  const group = view === 'home' ? categories.find((tab) => tab.id === category) : undefined
  const priority = (b: BatchSummary) =>
    canReview(b) ? 0 : canEdit(b) ? (b.state === 'RETURNED' ? 1 : 2)
      : waiting(b) && b.owner === user.id ? 3 : archive(b) ? (b.state === 'VOID' ? 6 : 5) : 4
  const visible = (group ? matched.filter(group.matches) : matched).sort((a, b) => {
    if (history) return b.updated_at.localeCompare(a.updated_at)
    return priority(a) - priority(b) ||
      (canReview(a) ? a.updated_at.localeCompare(b.updated_at) : b.updated_at.localeCompare(a.updated_at))
  })
  const pagination = planPage(visible, filters.page)
  const rows = pagination.rows
  const previewId = chosenPreview === null ? null :
    (rows.find((b) => b.id === chosenPreview)?.id ?? rows.find((b) => b.summary.total > 0)?.id ?? rows[0]?.id)
  const closedFilters = completedStates.filter(
    (value) => value !== 'PARTIALLY_APPROVED' || state === value || scoped.some((b) => b.state === value),
  )
  const planUnit = (n: number) => tr('份计划', n === 1 ? 'plan' : 'plans')
  const listFilterActive = !!(category !== 'all' || search.trim() || state !== 'all' || scopeOwner || scopeWarehouse || scopePeriod || fromDay || toDay)
  return {
    periods, people, categories, pagination, planUnit, hasWorkQueue: planner || reviewer, closedFilters,
    awaitingWarehouse: user.warehouses.length === 0, listFilterActive, visible, previewId, canReview, canEdit, finalReady,
  }
}
