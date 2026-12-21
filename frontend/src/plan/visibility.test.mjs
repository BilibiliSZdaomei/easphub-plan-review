import test from 'node:test'
import assert from 'node:assert/strict'
import { accessLost, labelsChanged, missingPlanIds } from './visibility.ts'

test('label changes are matched by plan id and do not count as deletion', () => {
  const rows = [{ id: 'a', title: 'Same title', warehouse: 'UK_MAIN' },
                { id: 'b', title: 'Same title', warehouse: 'ES_NSC' }]
  const result = { visible_ids: ['b'], labels: { b: { title: 'Same title', warehouse: 'ES_NSC' } } }
  assert.equal(labelsChanged(rows, result), false)
  assert.equal(labelsChanged(rows, { visible_ids: [] }), false)
  result.labels.b.title = 'New title'
  assert.equal(labelsChanged(rows, result), true)
  result.labels.b = { title: 'Same title', warehouse: 'UK_MAIN' }
  assert.equal(labelsChanged(rows, result), true)
})

test('only a denied or missing plan read closes an open detail', () => {
  for (const status of [403, 404]) assert.equal(accessLost(Object.assign(new Error(), { status })), true)
  for (const status of [401, 409, 422, 429, 500, 503, undefined])
    assert.equal(accessLost(Object.assign(new Error(), { status })), false)
  assert.equal(accessLost(null), false)
})

test('only missing IDs disappear, including repeated rows and the last page', async () => {
  const ids = Array.from({ length: 205 }, (_, i) => String(i))
  const pages = []
  const gone = await missingPlanIds([...ids, '1'], async page => {
    pages.push(page.length)
    return { visible_ids: page.filter(id => id !== '1' && id !== '204').reverse() }
  })
  assert.deepEqual(pages, [100, 100, 5])
  assert.deepEqual([...gone], ['1', '204'])
})

test('a failed or incomplete check cannot be mistaken for an empty list', async () => {
  await assert.rejects(missingPlanIds(['a'], async () => ({})))
  await assert.rejects(missingPlanIds(['a'], async () => { throw new Error('offline') }))
  assert.equal((await missingPlanIds([], () => assert.fail())).size, 0)
})
