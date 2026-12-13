import { completedStates, localDay } from '../api'
import { tr, warehouseName } from '../i18n'
import { periodLabel } from '../periods'
import { reviewAccess } from '../plan/workflow'
import type { BatchSummary } from './types'
import type { QueueFilters } from './useQueueFilters'
export type QueueContext = {
  filters: QueueFilters
  view: string
  batches: BatchSummary[]
  user: { id: string; warehouses: string[] }
  reviewer: boolean
  planner: boolean
}
export function collectQueue({ filters, user, view, planner, reviewer, batches }: QueueContext) {
  const { search, state, scopeWarehouse, scopePeriod, fromDay, toDay, chosenPreview } = filters
  const scopeRows = batches.filter(
    (b) =>
      (!scopeWarehouse || b.warehouse === scopeWarehouse) &&
      (!fromDay || localDay(b.updated_at) >= fromDay) &&
      (!toDay || localDay(b.updated_at) <= toDay),
  )
  const scoped = scopePeriod ? scopeRows.filter((b) => b.period === scopePeriod) : scopeRows
  const archive = (b: BatchSummary) => completedStates.includes(b.state) || b.state === 'VOID'
  const periodOptions = new Map<string, { label: string; start: string }>()
  for (const batch of batches) {
    if ((scopeWarehouse && batch.warehouse !== scopeWarehouse) || (view === 'history' && !archive(batch)))
      continue
    periodOptions.set(batch.period, {
      label: periodLabel(batch.period, batch.period_info?.label),
      start: batch.period_info?.start || batch.period,
    })
  }
  const periods = [...periodOptions.entries()].sort(
    ([a, x], [b, y]) => y.start.localeCompare(x.start) || b.localeCompare(a),
  )
  const current = scoped.filter((b) => !archive(b))
  const canReview = (b: BatchSummary) => {
    const { canClaim, reviewing } = reviewAccess(b, user.id, reviewer)
    return canClaim || reviewing
  }
  const canEdit = (b: BatchSummary) =>
    planner && b.owner === user.id && ['DRAFT', 'RETURNED'].includes(b.state)
  const isPending = (b: BatchSummary) => canReview(b) || canEdit(b)
  const pending = scoped.filter(isPending)
  const ready = scoped.filter((b) => planner && b.owner === user.id && b.has_release && !isPending(b))
  const taskCount = reviewer || planner ? pending.length : current.length
  const returnedCount = scoped.filter((b) => b.state === 'RETURNED').length
  const planUnit = (n: number) => tr('份计划', n === 1 ? 'plan' : 'plans')
  const closed = scoped.filter((b) => completedStates.includes(b.state))
  const priority = (b: BatchSummary) => (canReview(b) ? 0 : canEdit(b) ? (b.state === 'RETURNED' ? 1 : 2) : 3)
  const hasWorkQueue = planner || reviewer
  const baseList =
    view === 'history'
      ? scoped.filter(archive)
      : view === 'home'
        ? hasWorkQueue
          ? [...pending, ...ready]
          : current
        : scoped
  const homeStates = hasWorkQueue
    ? [...(planner ? ['DRAFT', 'RETURNED', 'APPROVED'] : []), ...(reviewer ? ['SUBMITTED', 'IN_REVIEW'] : [])]
    : ['DRAFT', 'SUBMITTED', 'IN_REVIEW', 'RETURNED']
  const closedFilters = completedStates.filter(
    (value) => value !== 'PARTIALLY_APPROVED' || state === value || scoped.some((b) => b.state === value),
  )
  const awaitingWarehouse = user.warehouses.length === 0
  const listFilterActive = !!(
    search.trim() ||
    state !== 'all' ||
    scopeWarehouse ||
    scopePeriod ||
    fromDay ||
    toDay
  )
  const finalReady = (b: BatchSummary) =>
    b.state === 'IN_REVIEW' && b.summary.total > 0 && b.summary.reviewed === b.summary.total
  const matchesState = (b: BatchSummary) =>
    state === 'all' ||
    (state === 'awaitingFinal'
      ? finalReady(b)
      : state === 'pending'
        ? isPending(b)
        : state === 'active'
          ? !archive(b)
          : state === 'completed'
            ? completedStates.includes(b.state)
            : b.state === state)
  const visible = baseList
    .filter(
      (b) =>
        matchesState(b) &&
        [b.title, b.number, b.warehouse_name, warehouseName(b.warehouse_name)]
          .join(' ')
          .toLowerCase()
          .includes(search.trim().toLowerCase()),
    )
    .sort((a, b) => {
      if (view === 'history') return b.updated_at.localeCompare(a.updated_at)
      return (
        priority(a) - priority(b) ||
        (canReview(a) ? a.updated_at.localeCompare(b.updated_at) : b.updated_at.localeCompare(a.updated_at))
      )
    })
  const previewId =
    chosenPreview === null
      ? null
      : (visible.find((b) => b.id === chosenPreview)?.id ??
        visible.find((b) => b.summary.total > 0)?.id ??
        visible[0]?.id)

  return {
    periods,
    taskCount,
    returnedCount,
    closed,
    planUnit,
    hasWorkQueue,
    homeStates,
    closedFilters,
    awaitingWarehouse,
    listFilterActive,
    visible,
    previewId,
    canReview,
    canEdit,
    finalReady,
  }
}
