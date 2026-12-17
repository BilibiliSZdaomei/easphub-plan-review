import assert from 'node:assert/strict'
import test from 'node:test'
import {
  capturePlanPosition,
  clearPlanPosition,
  pinnedRound,
  readPlanReload,
  rememberPlanRoute,
  restorePlanScroll,
} from './planReload.ts'

const base = 'https://example.test/plan-review/?trial=all'
const route = { owner: 'alice', batchId: 'a'.repeat(32), origin: 'plans' }
const view = {
  versionId: 'b'.repeat(32), page: 3, q: 'A', filter: 'all', focused: true,
  tableState: { filters: { model: ['A'] }, sortKey: 'material_code', sortDirection: 'desc' },
}
function browser(t) {
  const events = new EventTarget()
  const store = new Map()
  const grid = { scrollTop: 236, scrollLeft: 832, scrollTo({ top, left }) { this.scrollTop = top; this.scrollLeft = left } }
  globalThis.document = { querySelector: () => grid }
  globalThis.window = Object.assign(events, {
    history: { state: { other: 42 }, replaceState(value) { this.state = value } },
    performance: { getEntriesByType: () => [{ type: 'reload' }] },
    sessionStorage: { getItem: k => store.get(k), setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k) },
    scrollY: 333,
    scrollTo({ top }) { this.scrollY = top },
  })
  t.after(() => { delete globalThis.window; delete globalThis.document })
  rememberPlanRoute(route)
  return { store, grid, exit: () => events.dispatchEvent(new Event('pagehide')) }
}
const reload = (user = route.owner, url = base) => readPlanReload(user, new URL(url))

test('only a refresh of the same entry and owner resumes a plan, direct links take priority', t => {
  browser(t)
  assert.equal(reload('bob'), null)
  for (const suffix of ['&plan=' + 'c'.repeat(32), '&work=summary']) assert.equal(reload('alice', base + suffix), null)
  for (const type of ['navigate', 'back_forward']) {
    window.performance.getEntriesByType = () => [{ type }]
    assert.equal(reload(), null)
  }
  window.performance.getEntriesByType = () => [{ type: 'reload' }]
  assert.equal(reload().batchId, route.batchId)
  rememberPlanRoute(null)
  assert.deepEqual(window.history.state, { other: 42 })
  assert.equal(reload(), null)
})

test('refresh drops a retired total filter and sort, preserving the other filters', t => {
  const { exit } = browser(t)
  const tableState = { ...view.tableState, filters: { model: ['A'], order_total: { min: 10 } }, sortKey: 'order_total' }
  const stop = capturePlanPosition(route.owner, route.batchId, { ...view, tableState })
  exit()
  stop()
  assert.deepEqual(reload().position.tableState, { ...view.tableState, sortKey: '' })
})

test('rapid reloads keep the position until the first render or intentional exit', t => {
  const { exit, store, grid } = browser(t)
  const stop = capturePlanPosition(route.owner, route.batchId, view)
  assert.equal(store.size, 0)
  exit()
  stop()
  const { origin, position } = reload()
  assert.equal(origin, 'plans')
  assert.deepEqual(position, { ...view, scroll: { top: 236, left: 832, windowY: 333 } })
  assert.deepEqual(reload().position, position)
  clearPlanPosition()
  grid.scrollLeft = grid.scrollTop = window.scrollY = 0
  restorePlanScroll(position.scroll)
  assert.deepEqual([grid.scrollTop, grid.scrollLeft, window.scrollY], [236, 832, 333])
  exit()
  assert.equal(reload().position, null)
})

test('reloading follows an active plan and preserves an intentionally opened historical round', t => {
  const { exit } = browser(t)
  for (const followCurrent of [true, false, undefined]) {
    const stop = capturePlanPosition(route.owner, route.batchId, { ...view, followCurrent })
    exit()
    stop()
    assert.equal(pinnedRound(reload().position), followCurrent === false ? view.versionId : null)
  }
  assert.equal(pinnedRound(null), null)
})

test('other plans, corrupt data and restricted storage cannot apply old filters', t => {
  const { store, exit } = browser(t)
  const stop = capturePlanPosition(route.owner, route.batchId, view)
  exit()
  rememberPlanRoute({ ...route, batchId: 'c'.repeat(32) })
  assert.equal(reload().position, null)
  rememberPlanRoute(route)
  exit()
  store.set([...store.keys()][0], '{')
  assert.equal(reload().position, null)
  window.sessionStorage = null
  exit()
  stop()
  assert.deepEqual(reload(), { batchId: route.batchId, origin: route.origin, position: null })
})
