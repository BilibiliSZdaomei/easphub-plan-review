import { useEffect, useEffectEvent } from 'react'
import { api } from '../api'
import { missingPlanIds } from './visibility'

// Watch an open view without resetting the timer on every edit. Superseded
// responses must never remove rows from the next page or the next version.
export function useVisibleCheck(identity: string, check: (signal: AbortSignal) => Promise<void>) {
  const run = useEffectEvent(check)
  useEffect(() => {
    if (!identity) return
    const controller = new AbortController()
    let pending = false
    async function sync() {
      if (document.visibilityState !== 'visible' || pending) return
      pending = true
      try {
        await run(controller.signal)
      } catch {
        // Keep the current view on network errors and retry on the next tick.
      } finally {
        pending = false
      }
    }
    const timer = window.setInterval(sync, 5000)
    window.addEventListener('focus', sync)
    window.addEventListener('pageshow', sync)
    window.addEventListener('online', sync)
    document.addEventListener('visibilitychange', sync)
    return () => {
      controller.abort()
      window.clearInterval(timer)
      window.removeEventListener('focus', sync)
      window.removeEventListener('pageshow', sync)
      window.removeEventListener('online', sync)
      document.removeEventListener('visibilitychange', sync)
    }
  }, [identity])
}

export function usePlanVisibility(ids: string[], onLost: (missing: Set<string>) => void, management = false) {
  const identity = ids.length ? JSON.stringify([management, ...new Set(ids)]) : ''
  useVisibleCheck(identity, async signal => {
    const missing = await missingPlanIds(ids, page =>
      api<{ visible_ids: string[] }>('/plan-visibility', { ids: page, management }, 'POST', undefined, signal),
    )
    if (!signal.aborted && missing.size) onLost(missing)
  })
}
