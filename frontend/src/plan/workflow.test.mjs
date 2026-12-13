import assert from 'node:assert/strict'
import test from 'node:test'
import { reviewAccess, reviewOutcome, reviewPercentage } from './workflow.ts'

const unclaimed = { state: 'SUBMITTED', owner: 'planner', reviewer_id: null }
const assigned = { ...unclaimed, state: 'IN_REVIEW', reviewer_id: 'anna' }
const counts = { total: 3, reviewed: 0, rejected: 0, return_marked: 0 }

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
