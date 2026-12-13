import assert from 'node:assert/strict'
import test from 'node:test'
import { betweenDates, monthDays, recentRanges, shiftDay, shiftMonth } from './calendar.ts'

test('inclusive shortcuts cross a year and leap day', () => {
  const now = recentRanges('2027-01-03')
  assert.deepEqual(now.week, { fromDay: '2026-12-28', toDay: '2027-01-03' })
  assert.deepEqual(now.recent, { fromDay: '2026-12-05', toDay: '2027-01-03' })
  assert.deepEqual(now.previous, { fromDay: '2026-12-01', toDay: '2026-12-31' })
  assert.deepEqual(recentRanges('2024-03-01').previous, { fromDay: '2024-02-01', toDay: '2024-02-29' })
})
test('calendar weeks start on Monday and allow reverse selection across months', () => {
  assert.equal(monthDays('2026-02-13')[0], '2026-01-26')
  assert.equal(monthDays('2026-02-13')[6], '2026-02-01')
  assert.equal(monthDays('2024-02-01').filter((d) => d.startsWith('2024-02')).length, 29)
  assert.deepEqual(betweenDates('2026-04-02', '2026-03-30'), { fromDay: '2026-03-30', toDay: '2026-04-02' })
})
test('day and month navigation respect DST, leap years and month ends', () => {
  assert.equal(shiftDay('2026-03-29', 1), '2026-03-30')
  assert.equal(shiftDay('2026-10-25', 1), '2026-10-26')
  assert.equal(shiftMonth('2024-01-31', 1), '2024-02-29')
  assert.equal(shiftMonth('2025-03-31', -1), '2025-02-28')
})
