import type { RefObject } from 'react'
import { useEffect } from 'react'
import { api } from '../api'
type Cursor = { id: string; revision: number; batch_current_id: string }
export function useReviewSync(
  ver: Cursor | null,
  enabled: boolean,
  lock: RefObject<boolean>,
  queryIdentity: string,
  reload: (id: string, signal: AbortSignal) => Promise<void>,
) {
  useEffect(() => {
    if (!enabled || !ver) return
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
        if (
          !controller.signal.aborted &&
          !lock.current &&
          (head.revision !== cursor.revision || head.current_id !== cursor.batch_current_id)
        )
          await reload(cursor.id, controller.signal)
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
  }, [enabled, ver?.id, ver?.revision, ver?.batch_current_id, queryIdentity])
}
