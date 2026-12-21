import assert from 'node:assert/strict'
import test from 'node:test'
import { followsWorkflow, reviewAccess, reviewOutcome, reviewPercentage, syncTarget } from './workflow.ts'

const unclaimed = { state: 'SUBMITTED', owner: 'planner', reviewer_id: null }
const assigned = { ...unclaimed, state: 'IN_REVIEW', reviewer_id: 'anna' }
const counts = { total: 3, reviewed: 0, rejected: 0, return_marked: 0 }

test('a live tab follows returns, resubmissions and skipped rounds', () => {
  const open = { id: 'v1', batch_current_id: 'v1', revision: 7, state: 'IN_REVIEW', batch_state: 'IN_REVIEW' }
  assert.equal(syncTarget(open, { current_id: 'v1', revision: 7 }), null)
  assert.equal(syncTarget(open, { current_id: 'v2', revision: 7 }), 'v2')
  const draft = { id: 'v2', batch_current_id: 'v2', revision: 1, state: 'DRAFT', batch_state: 'RETURNED' }
  assert.equal(followsWorkflow(draft), true)
  assert.equal(syncTarget(draft, { current_id: 'v2', revision: 3 }), 'v2')
  assert.equal(syncTarget(draft, { current_id: 'v4', revision: 4 }), 'v4')
  assert.equal(syncTarget({ ...open, batch_current_id: 'v2' }, { current_id: 'v3', revision: 8 }), null)
  assert.equal(followsWorkflow({ ...draft, batch_state: 'VOID' }), false)
  for (const state of ['APPROVED', 'REJECTED', 'RETURNED', 'RELEASED_WITH_RETURNS'])
    assert.equal(followsWorkflow({ ...open, state }), false)
})

test('a title or country correction refreshes the selected round without jumping out of history', () => {
  const open = { id: 'v1', batch_current_id: 'v1', revision: 7, state: 'IN_REVIEW', batch_state: 'IN_REVIEW',
    batch_title: 'UK order', batch_warehouse: 'UK_MAIN' }
  const head = { current_id: 'v1', revision: 7, batch_title: 'UK order', batch_warehouse: 'UK_MAIN' }
  assert.equal(syncTarget(open, head), null)
  assert.equal(syncTarget(open, { ...head, batch_title: 'Week 52' }), 'v1')
  assert.equal(syncTarget(open, { ...head, revision: 6 }), null)
  assert.equal(syncTarget(open, { ...head, current_id: 'v2', batch_title: 'New' }), 'v2')
  const history = { ...open, batch_current_id: 'v2', state: 'RETURNED' }
  assert.equal(syncTarget(history, { ...head, current_id: 'v2' }), null)
  assert.equal(syncTarget(history, { ...head, current_id: 'v2', batch_warehouse: 'ES_NSC' }), 'v1')
  assert.equal(syncTarget({ ...open, state: 'APPROVED' }, { ...head, batch_title: 'New' }), 'v1')
})

test('only another reviewer can claim a current submitted round', () => {
  assert.equal(reviewAccess(unclaimed, 'anna', true).canClaim, true)
  assert.equal(reviewAccess(unclaimed, 'planner', true).canClaim, false)
  assert.equal(reviewAccess(unclaimed, 'anna', false).canClaim, false)
  assert.equal(reviewAccess(unclaimed, 'anna', true, false).canClaim, false)
  assert.equal(reviewAccess(null, 'anna', true).canClaim, false)
})

test('only the assigned reviewer can make decisions on the current version', () => {
  assert.equal(reviewAccess(assigned, 'anna', true).reviewing, true)
  const other = reviewAccess(assigned, 'ben', true)
  assert.equal(other.reviewing || other.canClaim, false)
  assert.equal(reviewAccess(assigned, 'anna', true, false).reviewing, false)
  for (const state of ['DRAFT', 'APPROVED', 'VOID', 'RETURNED']) {
    assert.equal(reviewAccess({ ...assigned, state }, 'anna', true).reviewing, false)
  }
})

test('pending lines keep partial release unavailable', () => {
  const result = reviewOutcome({ ...counts, reviewed: 2, review_approved: 1, rejected: 1 })
  assert.equal(result.progress.pending, 1)
  assert.equal(result.splitReady, false)
  assert.equal(result.allApproved, false)
})

test('partial release counts exceptions and both kinds of returned lines', () => {
  const result = reviewOutcome({ ...counts, reviewed: 3, review_exception: 1, rejected: 1, return_marked: 1 })
  assert.equal(result.splitReady, true)
  assert.equal(result.approvedCount, 1)
  assert.equal(result.rejectedCount, 2)
  assert.equal(result.progress.pending, 0)
})

test('empty rounds and fully rejected rounds cannot be mistaken for all approved', () => {
  assert.equal(reviewOutcome({ ...counts, total: 0 }).allApproved, false)
  assert.equal(reviewOutcome({ ...counts, reviewed: 3, rejected: 3 }).splitReady, false)
  const approved = reviewOutcome({ ...counts, reviewed: 3, review_approved: 2, review_exception: 1 })
  assert.equal(approved.allApproved, true)
  assert.equal(approved.splitReady, false)
})

test('review progress distinguishes very small, near-complete and complete rounds', () => {
  assert.equal(reviewPercentage(0, 0), '0%')
  assert.equal(reviewPercentage(0, 50), '0%')
  assert.equal(reviewPercentage(1, 10000), '<0.1%')
  assert.equal(reviewPercentage(1, 3), '33.3%')
  assert.equal(reviewPercentage(10, 50), '20%')
  assert.equal(reviewPercentage(9999, 10000), '>99.9%')
  assert.equal(reviewPercentage(50, 50), '100%')
})
