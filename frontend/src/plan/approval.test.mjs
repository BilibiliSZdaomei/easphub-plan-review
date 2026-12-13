import assert from 'node:assert/strict'
import test from 'node:test'
import { newApprovals } from './approval.ts'

const summary = {
  total: 3,
  reviewed: 3,
  review_approved: 2,
  review_exception: 1,
  rejected: 0,
  return_marked: 0,
}
const plan = { current_id: 'a', owner: 'planner', state: 'APPROVED', title: 'UK', summary }

test('planner receives one celebration per newly approved version, including exceptions', () => {
  const seen = new Set()
  const second = { ...plan, current_id: 'b' }
  assert.deepEqual(newApprovals([plan, second, plan], 'planner', seen), [plan, second])
  assert.deepEqual(newApprovals([plan], 'planner', seen), [])
  const revised = { ...plan, current_id: 'new-round' }
  assert.deepEqual(newApprovals([revised], 'planner', seen), [revised])
})

test('complete row decisions, split releases and other owners never qualify by themselves', () => {
  const seen = new Set()
  for (const state of [
    'DRAFT',
    'SUBMITTED',
    'IN_REVIEW',
    'RETURNED',
    'REJECTED',
    'VOID',
    'RELEASED_WITH_RETURNS',
    'PARTIALLY_APPROVED',
  ]) {
    assert.deepEqual(newApprovals([{ ...plan, state, has_release: true }], 'planner', seen), [])
  }
  assert.deepEqual(newApprovals([plan], 'supervisor', seen), [])
  assert.equal(seen.size, 0)
})

test('a legacy approved status cannot celebrate an empty or mixed result', () => {
  for (const delta of [
    { total: 0, reviewed: 0, review_approved: 0, review_exception: 0 },
    { reviewed: 2, review_approved: 1 },
    { reviewed: 2 },
    { review_exception: 0, rejected: 1 },
    { review_exception: 0, return_marked: 1 },
  ]) {
    assert.deepEqual(newApprovals([{ ...plan, summary: { ...summary, ...delta } }], 'planner', new Set()), [])
  }
})
