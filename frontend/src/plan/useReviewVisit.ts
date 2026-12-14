import { useEffect, useRef, type RefObject } from 'react'
import { planReview } from '../../package.json'
import { BASE, sessionCsrf } from '../api'
import type { RowReview, SaveReceipt } from './planClient'

export type ReviewExit = {
  prepare: () => Promise<void> | undefined
  resume: () => void
}

type View = {
  detail?: string
  focus: boolean
  query: string
  filters: string
  matches?: number
  bulk: boolean
  started: boolean
}
type Writer = (data: RowReview) => Promise<SaveReceipt>

// The server receives only cumulative numbers. Search terms, filter values and row IDs stay here.
function start(version: string) {
  const visit = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
    b.toString(16).padStart(2, '0'),
  ).join('')
  const csrf = sessionCsrf()
  const totals = {
    actions: 0,
    searches: 0,
    empty: 0,
    switches: 0,
    revisits: 0,
    details: 0,
    reopens: 0,
    undo: 0,
    redo: 0,
    focus: 0,
    shortcuts: 0,
    scroll: 0,
    saves: 0,
    failed: 0,
    response_ms: 0,
    active_ms: 0,
    bulk_rows: 0,
    bulk_ms: 0,
    quick_rows: 0,
    quick_ms: 0,
    completed: 0,
    started: 0,
    trials: 0,
    exit: 0,
  }
  const seen = new Set<string>(),
    filters = new Set<string>()
  let lastView: View | undefined,
    query = '',
    previous = Math.round(document.querySelector('.plan-scroll')?.scrollLeft ?? 0),
    sequence = 0,
    dirty = false,
    closingSession = false,
    busy = false
  let bulk: number | null = null,
    quick: { id: string; start: number } | null = null
  let last: number | null = null
  function tick() {
    const now = performance.now()
    if (last !== null) totals.active_ms += Math.min(30000, Math.max(0, Math.round(now - last)))
    last = !busy && !document.hidden && document.hasFocus() ? now : null
  }
  function stop() {
    tick()
    last = null
    quick = null
  }
  function send() {
    if (!dirty || closingSession) return
    dirty = false
    return fetch(BASE + '/work-records/visits/' + encodeURIComponent(version), {
      method: 'POST',
      credentials: 'same-origin',
      keepalive: true,
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ visit, build: planReview.ui_revision, sequence: ++sequence, totals }),
    }).then(
      (r) => {
        if (!r.ok) dirty = true
      },
      () => {
        dirty = true
      },
    )
  }
  function exit() {
    stop()
    if (!totals.completed && (totals.actions || totals.saves || totals.scroll || totals.details)) {
      totals.exit = 1
      dirty = true
    }
    return send()
  }
  function visibility() {
    if (document.hidden) {
      stop()
      send()
    } else tick()
  }
  function click(event: MouseEvent) {
    const el = event.target
    if (
      el instanceof Element &&
      el.closest('.plan-view, [role="dialog"], dialog') &&
      el.closest('button,a,summary,select,input[type=checkbox],[role=button]')
    ) {
      totals.actions++
      dirty = true
    }
  }
  function scroll(event: Event) {
    if (event.target instanceof HTMLElement && event.target.matches('.plan-scroll')) {
      const at = Math.round(event.target.scrollLeft)
      if (at !== previous) {
        totals.scroll += Math.abs(at - previous)
        previous = at
        dirty = true
      }
    }
  }
  function enter(id: string) {
    if (id !== quick?.id) {
      tick()
      quick = { id, start: totals.active_ms }
    }
  }
  function shortcut() {
    totals.shortcuts++
    totals.actions++
    dirty = true
  }
  function restore() {
    if (totals.exit) {
      totals.exit = 0
      dirty = true
    }
    tick()
  }
  const ctrl = new AbortController()
  const listen = { signal: ctrl.signal, capture: true, passive: true }
  for (const e of ['pointerdown', 'keydown', 'input', 'wheel', 'touchstart', 'focus'])
    window.addEventListener(e, tick, listen)
  window.addEventListener('blur', stop, { signal: ctrl.signal })
  window.addEventListener('pagehide', exit, listen)
  window.addEventListener('pageshow', restore, listen)
  document.addEventListener('visibilitychange', visibility, listen)
  document.addEventListener('click', click, listen)
  document.addEventListener('scroll', scroll, listen)
  window.addEventListener(
    'review-trial',
    () => {
      totals.trials++
      dirty = true
    },
    listen,
  )
  window.addEventListener('review-shortcut', shortcut, listen)
  const timer = window.setInterval(send, 15000)
  tick()
  return {
    enter,
    prepare() {
      const sent = exit()
      closingSession = true
      return sent
    },
    resume() {
      closingSession = false
      restore()
      void send()
    },
    close() {
      ctrl.abort()
      window.clearInterval(timer)
      exit()
    },
    changed(view: View) {
      if (!lastView && view.started) totals.started = 1
      // Initial focus, search and scroll can come from a reload, not a new user interaction.
      if (!lastView) query = view.query
      if (lastView && view.focus && !lastView.focus) {
        totals.focus++
        dirty = true
      }
      if (view.detail && view.detail !== lastView?.detail) {
        totals.details++
        if (seen.has(view.detail)) totals.reopens++
        seen.add(view.detail)
        dirty = true
      }
      if (lastView && lastView.filters !== view.filters) {
        totals.switches++
        if (filters.has(view.filters)) totals.revisits++
        dirty = true
      }
      filters.add(view.filters)
      if (view.matches !== undefined && query !== view.query) {
        query = view.query
        if (query) {
          totals.searches++
          if (!view.matches) totals.empty++
          dirty = true
        }
      }
      if (view.bulk !== !!lastView?.bulk) {
        tick()
        bulk = view.bulk ? totals.active_ms : null
      }
      lastView = view
    },
    history(direction: 'undo' | 'redo') {
      totals[direction]++
      dirty = true
    },
    complete() {
      stop()
      totals.completed = 1
      totals.exit = 0
      dirty = true
      send()
    },
    async save(write: Writer, data: RowReview) {
      const start = performance.now()
      busy = true
      tick()
      const mode = (data.interaction as { mode?: string })?.mode
      const from = mode === 'bulk' ? bulk : mode === 'quick' && quick?.id === data.ids[0] ? quick.start : null
      quick = null
      try {
        const result = await write(data)
        if (from !== null && result.count && totals.active_ms > from) {
          const kind = mode === 'bulk' ? 'bulk' : 'quick'
          totals[(kind + '_ms') as 'bulk_ms' | 'quick_ms'] += totals.active_ms - from
          totals[(kind + '_rows') as 'bulk_rows' | 'quick_rows'] += result.count
        }
        return result
      } catch (e) {
        totals.failed++
        throw e
      } finally {
        busy = false
        tick()
        totals.saves++
        totals.response_ms += Math.max(1, Math.round(performance.now() - start))
        dirty = true
      }
    },
  }
}

export function useReviewVisit(
  version: string | undefined,
  view: View,
  write: Writer,
  reviewExit: RefObject<ReviewExit | null>,
) {
  const ref = useRef<ReturnType<typeof start> | null>(null)
  useEffect(() => {
    if (!version) return
    const visit = start(version)
    ref.current = visit
    reviewExit.current = visit
    return () => {
      reviewExit.current = null
      visit.close()
      ref.current = null
    }
  }, [version, reviewExit])
  const { detail, focus, query, filters, matches, bulk, started } = view
  useEffect(() => {
    ref.current?.changed({ detail, focus, query, filters, matches, bulk, started })
  }, [version, detail, focus, query, filters, matches, bulk, started])
  return {
    enter: (id: string) => ref.current?.enter(id),
    saveReviews: (data: RowReview) => ref.current?.save(write, data) ?? write(data),
    history: (action: 'undo' | 'redo') => ref.current?.history(action),
    async transition(request: Promise<any>) {
      const visit = ref.current
      const receipt = await request
      visit?.complete()
      return receipt
    },
  }
}
