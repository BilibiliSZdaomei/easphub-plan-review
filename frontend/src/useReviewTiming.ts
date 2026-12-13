import { useEffect, useRef } from 'react'
import { api } from './api'

export async function readMaterial(version: string, id: string) {
  const start = performance.now()
  const row = await api('/versions/' + version + '/items/' + id + '?with_context=true')
  return { ...row, requestMs: Math.max(1, Math.round(performance.now() - start)) }
}

// Measure only time spent in the foreground on this detail, never a gap between saves.
// No values, keys, positions or browsing history are collected.
export function useReviewTiming(id: string | undefined) {
  const timer = useRef<{ snapshot: () => number; resume: () => void } | null>(null)
  useEffect(() => {
    if (!id) return
    let total = 0,
      paused = false,
      last: number | null = null
    function advance() {
      const now = performance.now()
      if (last !== null) total += Math.min(30000, now - last)
      last = !paused && !document.hidden && document.hasFocus() ? now : null
    }
    function stop() {
      advance()
      last = null
    }
    function resume() {
      paused = false
      advance()
    }
    function snapshot() {
      paused = true
      stop()
      return Math.round(total)
    }
    timer.current = { snapshot, resume }
    const events = ['pointerdown', 'keydown', 'input', 'wheel', 'touchstart', 'focus']
    events.forEach((type) => window.addEventListener(type, advance, { passive: true, capture: true }))
    window.addEventListener('blur', stop)
    document.addEventListener('visibilitychange', advance)
    resume()
    return () => {
      timer.current = null
      events.forEach((type) => window.removeEventListener(type, advance, true))
      window.removeEventListener('blur', stop)
      document.removeEventListener('visibilitychange', advance)
    }
  }, [id])
  return timer
}
