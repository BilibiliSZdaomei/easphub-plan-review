import type { RefObject } from 'react'
import { useEffect } from 'react'
import { api } from '../api'
import { followsWorkflow, syncTarget, type ReviewCursor } from './workflow'
export function useReviewSync(
  ver: ReviewCursor | null,
  enabled: boolean,
  lock: RefObject<boolean>,
  queryIdentity: string,
  reload: (id: string, signal: AbortSignal) => Promise<void>,
) {
  useEffect(() => {
    if (!enabled || !ver || !followsWorkflow(ver)) return
    const cursor = ver
    const controller = new AbortController()
    let checking = false
    async function sync() {
      if (document.visibilityState !== 'visible' || checking || lock.current) return
      checking = true
      try {
        const head = await api<{ revision: number; current_id: string }>(
          '/versions/' + cursor.id + '/review-head',
          undefined,
          'GET',
          undefined,
          controller.signal,
        )
        const target = syncTarget(cursor, head)
        if (target && !controller.signal.aborted && !lock.current)
          await reload(target, controller.signal)
      } catch {
        /* The next focus or timer retries quietly. */
      } finally {
        checking = false
      }
    }
    const timer = window.setInterval(sync, 15000)
    window.addEventListener('focus', sync)
    document.addEventListener('visibilitychange', sync)
    return () => {
      controller.abort()
      clearInterval(timer)
      window.removeEventListener('focus', sync)
      document.removeEventListener('visibilitychange', sync)
    }
  }, [enabled, ver?.id, ver?.revision, ver?.state, ver?.batch_current_id, ver?.batch_state, queryIdentity])
}
