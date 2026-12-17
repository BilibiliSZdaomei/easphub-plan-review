import { test } from 'node:test'
import assert from 'node:assert/strict'
import { figures, appendPage, periodFigures } from './fulfillment.ts'
const filled = { start: '2026-11-02', met: 3, missed: 1, unknown: 0 }
const page = {
  country: '英国',
  sku: '001',
  snapshot: 'one',
  cutoff: '2026-12-01',
  preview: true,
  periods: { 30: filled, 90: { ...filled, start: '2026-09-03', missed: 2 } },
  misses: [{ day: '2026-11-02', id: 'A' }],
}
test('unknown, no orders and an actual zero have different meanings', () => {
  const rate = (p) => figures({ ...page, periods: { 30: { ...filled, ...p } } }, 30).percent
  assert.equal(rate({}), '75.0%')
  assert.equal(rate({ unknown: 1 }), null)
  assert.equal(rate({ met: 0, missed: 0 }), null)
  assert.equal(rate({ met: 0 }), '0.0%')
})
test('hover summaries match the drawer without loading missed orders', () => {
  for (const days of [30, 90]) {
    const stats = periodFigures(page.periods[days])
    const { orders, more, ...drawer } = figures(page, days)
    assert.deepEqual(stats, drawer)
  }
  assert.equal(periodFigures({ met: 0, missed: 1, unknown: 0 }).percent, '0.0%')
  assert.equal(periodFigures({ met: 0, missed: 0, unknown: 0 }).percent, null)
  assert.equal(periodFigures({ met: 5, missed: 0, unknown: 1 }).percent, null)
})
test('windows share the same snapshot, pagination cannot mix parts or duplicate order lines', () => {
  assert.equal(figures(page, 30).more, false)
  assert.equal(figures(page, 90).more, true)
  const next = { ...page, offset: 1, misses: [{ day: '2026-10-01', id: 'B' }] }
  const result = appendPage(page, next)
  assert.equal(figures(result, 90).more, false)
  assert.equal(figures(result, 30).orders.length, 1)
  assert.equal(figures(result, 90).percent, '60.0%')
  for (const mismatch of [
    { snapshot: 'two' },
    { country: '荷兰' },
    { sku: '1' },
    { offset: 0 },
    { misses: page.misses },
  ])
    assert.throws(() => appendPage(page, { ...next, ...mismatch }))
})
