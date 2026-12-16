import assert from 'node:assert/strict'
import test from 'node:test'
import { planPage, planSearch } from './planSearch.ts'

test('combine warehouse, person, month and code regardless of order or case', () => {
  const fields = ['AB类补货', 'PR-20260101-ZZ0042', '英国中心仓', '2026-01', '林岚 Robin', null]
  assert.ok(planSearch('  Robin   英国  2026-01  ＺＺ００  ')(fields))
  assert.ok(planSearch('pr—2026 ab类')(fields))
  assert.ok(!planSearch('林岚 荷兰')(fields))
  assert.ok(planSearch('   ')(fields))
})
test('removing the last plan on a page steps back to a populated page', () => {
  const items = Array.from({ length: 13 }, (_, n) => n)
  assert.deepEqual(planPage(items, 2).rows, [12])
  assert.equal(planPage(items.slice(0, 12), 2).page, 1)
  assert.equal(planPage([], 2).page, 1)
})
