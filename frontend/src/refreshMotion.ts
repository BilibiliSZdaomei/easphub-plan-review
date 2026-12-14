import { RefreshCw, TriangleAlert } from 'lucide-react'

export type RefreshResult = 'success' | 'error' | 'superseded'
export type RefreshPhase = 'idle' | 'pending' | 'success' | 'error'
export const turnMs = 700

export function refreshIcon(phase: RefreshPhase) {
  return phase === 'error' ? TriangleAlert : RefreshCw
}

export function finishRefreshTurn(turn: Animation | null, result: RefreshResult) {
  if (!turn) return
  if (result !== 'success') {
    turn.cancel()
    return
  }
  // Stop at the next whole turn, even when the request finished before frame one.
  const elapsed = Number(turn.currentTime ?? 0)
  turn.effect?.updateTiming({ iterations: Math.max(1, Math.ceil(elapsed / turnMs)) })
}
