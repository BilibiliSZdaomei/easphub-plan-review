import { test } from 'node:test'
import assert from 'node:assert/strict'
import { checkedQuantities, draftKey, parseCopy, quantitiesOnly, retention } from './draftRecovery.ts'

test('copies are isolated by account, batch and version, and contain only quantities', () => {
  const keys = [
    ['a', 'b', 'v'],
    ['c', 'b', 'v'],
    ['a', 'b', 'w'],
    ['a', 'c', 'v'],
  ].map((args) => draftKey(...args))
  assert.equal(new Set(keys).size, 4)
  const edits = quantitiesOnly({
    one: { sea_plan_qty: '0', air_plan_qty: '', note: 'not stored' },
    two: { decision: 'accepted' },
  })
  assert.equal(JSON.stringify(edits), '{"one":{"sea_plan_qty":"0","air_plan_qty":""}}')
  const raw = JSON.stringify({ revision: 3, time: 100, edits })
  assert.equal(parseCopy(raw, 100 + retention - 1).revision, 3)
  for (const invalid of [
    '',
    'bad',
    'null',
    '{}',
    '{"time":100,"revision":1,"edits":{"a":{"decision":"accepted"}}}',
  ])
    assert.equal(parseCopy(invalid, 110), null)
  assert.equal(parseCopy(raw, 99), null)
  assert.equal(parseCopy(raw, 100 + retention), null)
})
test('all pages must match before recovery, original values are skipped', async () => {
  const edits = Object.fromEntries(
    Array.from({ length: 66 }, (_, i) => ['row-' + i, { air_plan_qty: '0', sea_plan_qty: '20' }]),
  )
  const copy = { edits, revision: 17 }
  const page = (ids) => ({
    revision: 17,
    items: ids.map((id) => ({ id, input: { air_plan_qty: 1, sea_plan_qty: 20 } })),
  })
  const calls = []
  const restored = await checkedQuantities(copy, async (ids) => {
    calls.push(ids.length)
    return page(ids)
  })
  assert.deepEqual(calls, [64, 2])
  assert.deepEqual(restored['row-65'], { air_plan_qty: '0' })
  await assert.rejects(
    checkedQuantities(copy, async (ids) => ({ ...page(ids), revision: ids.length === 2 ? 18 : 17 })),
    /stale/,
  )
  await assert.rejects(
    checkedQuantities(copy, async (ids) => page(ids.slice(1))),
    /stale/,
  )
  await assert.rejects(
    checkedQuantities(copy, async (ids) =>
      page(
        ids
          .reverse()
          .slice()
          .map(() => 'foreign'),
      ),
    ),
    /stale/,
  )
})
