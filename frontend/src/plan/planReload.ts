import type { TableState } from '../ReviewTable'

type PlanRoute = { owner: string; batchId: string; origin: string }
type PlanScroll = { top: number; left: number; windowY: number }
export type PlanPosition = {
  versionId: string
  followCurrent?: boolean
  q: string
  filter: string
  page: number
  tableState: TableState
  focused: boolean
  scroll: PlanScroll
}

// Older clients recorded a version even while the user was following the live plan.
// Only keep a specific round when the user was already looking at history.
export function pinnedRound(position: PlanPosition | null) {
  return position?.followCurrent === false ? position.versionId : null
}

const positionKey = 'plan.review.position.v1'
const planId = /^[0-9a-f]{32}$/
const table = () => document.querySelector<HTMLElement>('.plan-table-panel .plan-scroll')

// Keep the route on this browser history entry, without turning a reload into a new Back step.
export function rememberPlanRoute(route: PlanRoute | null) {
  const state = window.history.state
  if (!route && !state?.reviewPlan) return
  const next = { ...state }
  if (route) next.reviewPlan = route
  else delete next.reviewPlan
  window.history.replaceState(next, '')
}

export function readPlanReload(owner: string, url: URL) {
  const route: PlanRoute | undefined = window.history.state?.reviewPlan
  const navigation = window.performance.getEntriesByType('navigation')[0] as
    | PerformanceNavigationTiming
    | undefined
  if (
    navigation?.type !== 'reload' ||
    url.searchParams.has('plan') ||
    url.searchParams.has('work') ||
    !route ||
    route.owner !== owner ||
    !planId.test(route.batchId)
  ) {
    clearPlanPosition()
    return null
  }

  const { batchId, origin } = route
  return { batchId, origin, position: readPosition(owner, batchId) }
}

// Keep the snapshot through a second reload while data is loading. Consume it on render or in-app exit.
export function clearPlanPosition() {
  try {
    window.sessionStorage.removeItem(positionKey)
  } catch {
    // Storage can be disabled.
  }
}

function readPosition(owner: string, batchId: string): PlanPosition | null {
  try {
    const raw = window.sessionStorage.getItem(positionKey)
    if (!raw) return null
    const saved = JSON.parse(raw)
    if (saved?.owner !== owner || saved.batchId !== batchId) return null
    const p: PlanPosition = saved.position
    if (
      !planId.test(p.versionId) ||
      typeof p.q !== 'string' ||
      typeof p.filter !== 'string' ||
      !Number.isSafeInteger(p.page) ||
      p.page < 1 ||
      !Number.isFinite(p.scroll?.top) ||
      !Number.isFinite(p.scroll.left) ||
      !Number.isFinite(p.scroll.windowY) ||
      typeof p.focused !== 'boolean' ||
      !p.tableState?.filters ||
      typeof p.tableState.sortKey !== 'string' ||
      !['asc', 'desc'].includes(p.tableState.sortDirection)
    )
      return null
    // Do not restore an invisible filter or sort from a retired column.
    delete p.tableState.filters.order_total
    if (p.tableState.sortKey === 'order_total') p.tableState.sortKey = ''
    return p
  } catch {
    // The same plan can still open when the browser blocks session storage.
    return null
  }
}

// Only capture display settings on page exit. Never replay edits, checked rows or approval actions.
export function capturePlanPosition(owner: string, batchId: string, view: Omit<PlanPosition, 'scroll'>) {
  function capture() {
    const grid = table()
    const scroll = { top: grid?.scrollTop ?? 0, left: grid?.scrollLeft ?? 0, windowY: window.scrollY }
    try {
      const position = { ...view, scroll }
      window.sessionStorage.setItem(positionKey, JSON.stringify({ owner, batchId, position }))
    } catch {
      // Optional, per-tab display settings.
    }
  }
  window.addEventListener('pagehide', capture)
  return () => window.removeEventListener('pagehide', capture)
}

export function restorePlanScroll(scroll: PlanScroll) {
  const grid = table()
  if (grid) grid.scrollTo({ top: scroll.top, left: scroll.left, behavior: 'instant' })
  window.scrollTo({ top: scroll.windowY, behavior: 'instant' })
}
