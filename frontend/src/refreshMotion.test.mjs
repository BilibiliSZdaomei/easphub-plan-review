import assert from 'node:assert/strict'
import test from 'node:test'
import { RefreshCw, TriangleAlert } from 'lucide-react'
import { finishRefreshTurn, refreshIcon, turnMs } from './refreshMotion.ts'

test('refresh keeps its arrows on success and reserves the warning for failures', () => {
  for (const phase of ['idle', 'pending', 'success']) assert.equal(refreshIcon(phase), RefreshCw)
  assert.equal(refreshIcon('error'), TriangleAlert)
})

test('fast and slow refreshes finish their current turn without an extra revolution', () => {
  for (const [currentTime, expected] of [[null, 1], [12, 1], [turnMs, 1], [turnMs + 1, 2], [2.5 * turnMs, 3]]) {
    let timing
    const turn = { currentTime, effect: { updateTiming: (t) => { timing = t } } }
    finishRefreshTurn(turn, 'success')
    assert.deepEqual(timing, { iterations: expected })
  }
  finishRefreshTurn(null, 'success') // reduced motion
  for (const result of ['error', 'superseded']) {
    let cancelled = false
    finishRefreshTurn({ cancel: () => { cancelled = true } }, result)
    assert.equal(cancelled, true)
  }
})
