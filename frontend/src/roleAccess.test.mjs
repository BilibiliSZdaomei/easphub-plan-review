import assert from 'node:assert/strict'
import test from 'node:test'
import { canAdmin, canPlan, canReview } from './roleAccess.ts'

test('review administrators see the same administrative, review and planning actions as administrators', () => {
  for (const role of ['REVIEW_ADMIN', 'ADMIN']) {
    assert.ok(canAdmin([role]))
    assert.ok(canReview([role]))
    assert.ok(canPlan([role]))
  }
})

test('ordinary accounts keep their existing access', () => {
  for (const roles of [['PLANNER'], ['REVIEWER'], ['REVIEWER', 'PLANNER'], [], ['UNKNOWN']]) {
    assert.equal(canAdmin(roles), false)
    assert.equal(canReview(roles), roles.includes('REVIEWER'))
    assert.equal(canPlan(roles), roles.some(role => role === 'PLANNER' || role === 'REVIEWER'))
  }
})
