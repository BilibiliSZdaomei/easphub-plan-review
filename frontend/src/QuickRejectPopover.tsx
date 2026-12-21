import {useLayoutEffect, useRef, useState} from 'react'
import {createPortal} from 'react-dom'
import {tr} from './i18n'
import RejectionReasonEditor from './RejectionReasonEditor'
import {Notice} from './ui'
import './quick-reject-popover.css'

type Props = {
  id: string
  anchor: HTMLButtonElement
  code: string
  initialReason: string
  onReasonChange: (reason: string) => void
  busy: boolean
  error?: string
  onConfirm: () => void
  onClose: (discard?:boolean) => void
}

const focusable = 'button:not(:disabled),textarea:not(:disabled),input:not(:disabled)'

function place(panel: HTMLFormElement, anchor: HTMLButtonElement) {
  const edge = 8, gap = 7
  const viewport = window.visualViewport
  const left = (viewport?.offsetLeft ?? 0) + edge
  const top = (viewport?.offsetTop ?? 0) + edge
  const right = left + (viewport?.width ?? document.documentElement.clientWidth) - edge * 2
  const bottom = top + (viewport?.height ?? document.documentElement.clientHeight) - edge * 2
  const rect = anchor.getBoundingClientRect()
  panel.style.maxWidth = Math.max(1, right - left) + 'px'
  const width = panel.offsetWidth
  const fitsLeft = rect.left - gap - width >= left
  const fitsRight = rect.right + gap + width <= right
  let x: number, y: number
  if (fitsLeft || fitsRight) {
    panel.style.maxHeight = Math.max(1, bottom - top) + 'px'
    x = fitsLeft ? rect.left - gap - width : rect.right + gap
    y = rect.top
  } else {
    const above = rect.top - gap - top
    const below = bottom - rect.bottom - gap
    const openAbove = above > below
    panel.style.maxHeight = Math.max(1, openAbove ? above : below) + 'px'
    x = rect.right - width
    y = openAbove ? rect.top - gap - panel.offsetHeight : rect.bottom + gap
  }
  panel.style.left = Math.max(left, Math.min(x, right - width)) + 'px'
  panel.style.top = Math.max(top, Math.min(y, bottom - panel.offsetHeight)) + 'px'
}

export default function QuickRejectPopover({id, anchor, code, initialReason, onReasonChange, busy, error, onConfirm, onClose}: Props) {
  // Keep the controlled editor local. Typing should not render the table.
  const [reason, setReason] = useState(initialReason)
  function editReason(value: string) {
    setReason(value)
    onReasonChange(value)
  }
  const panel = useRef<HTMLFormElement>(null)
  const latest = useRef({busy, onClose})
  useLayoutEffect(() => { latest.current = {busy, onClose} }, [busy, onClose])
  useLayoutEffect(() => {
    const node = panel.current!
    const viewport = window.visualViewport
    const tableScroll = anchor.closest<HTMLElement>('.plan-scroll')
    const headerCell = anchor.closest('table')?.querySelector<HTMLElement>('thead th')
    function position() {
      if (!anchor.isConnected || !anchor.getClientRects().length) {
        latest.current.onClose()
        return
      }
      if (tableScroll && !latest.current.busy) {
        const frame = tableScroll.getBoundingClientRect()
        const row = anchor.getBoundingClientRect()
        const visibleTop = Math.max(frame.top, headerCell?.getBoundingClientRect().bottom ?? frame.top)
        if (row.bottom <= visibleTop || row.top >= frame.top + tableScroll.clientHeight ||
            row.right <= frame.left || row.left >= frame.left + tableScroll.clientWidth) {
          latest.current.onClose()
          return
        }
      }
      place(node, anchor)
    }
    function outside(event: Event) {
      const path = event.composedPath()
      if (!latest.current.busy && !path.includes(anchor) && !path.includes(node)) latest.current.onClose()
    }
    function keydown(event: KeyboardEvent) {
      const path = event.composedPath()
      if (!path.includes(anchor) && !path.includes(node)) return
      if (event.isComposing || event.defaultPrevented) return
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        if (!latest.current.busy) {
          anchor.focus({preventScroll: true})
          latest.current.onClose()
        }
      } else if (path.includes(anchor) && !event.shiftKey && (event.key === 'Tab' || event.key === 'ArrowDown')) {
        const first = node.querySelector<HTMLElement>(focusable)
        if (first) {
          event.preventDefault()
          first.focus({preventScroll: true})
        }
      } else if (event.key === 'Tab' && path.includes(node)) {
        const items = node.querySelectorAll<HTMLElement>(focusable)
        if (event.shiftKey && document.activeElement === items[0]) {
          event.preventDefault()
          anchor.focus({preventScroll: true})
        } else if (!event.shiftKey && document.activeElement === items[items.length - 1]) {
          // Continue the table's native tab order after the trigger.
          anchor.focus({preventScroll: true})
          latest.current.onClose()
        }
      }
    }
    position()
    const size = new ResizeObserver(position)
    size.observe(anchor)
    size.observe(node)
    if (tableScroll) size.observe(tableScroll)
    // Unmounting a virtualized row or scrolling away must not leave a detached action.
    const visibility = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting && !latest.current.busy && !node.contains(document.activeElement)) latest.current.onClose()
    })
    visibility.observe(anchor)
    window.addEventListener('scroll', position, true)
    window.addEventListener('resize', position)
    viewport?.addEventListener('scroll', position)
    viewport?.addEventListener('resize', position)
    document.addEventListener('pointerdown', outside, true)
    document.addEventListener('focusin', outside, true)
    document.addEventListener('keydown', keydown, true)
    return () => {
      size.disconnect()
      visibility.disconnect()
      window.removeEventListener('scroll', position, true)
      window.removeEventListener('resize', position)
      viewport?.removeEventListener('scroll', position)
      viewport?.removeEventListener('resize', position)
      document.removeEventListener('pointerdown', outside, true)
      document.removeEventListener('focusin', outside, true)
      document.removeEventListener('keydown', keydown, true)
    }
  }, [anchor])

  const full = document.fullscreenElement
  const host = anchor.closest('dialog[open]') ?? (full && full !== document.documentElement ? full : document.body)
  return createPortal(<form ref={panel} id={id} className="quick-reject-popover" role="dialog"
    aria-labelledby={id + '-title'} aria-describedby={id + '-code'} aria-busy={busy}
    onSubmit={event => { event.preventDefault(); if (!busy) onConfirm() }}>
    <header><strong id={id + '-title'}>{tr('不批准', 'Reject line')}</strong><span id={id + '-code'}>{code}</span></header>
    <RejectionReasonEditor value={reason} onChange={editReason} disabled={busy}/>
    {error && <Notice tone="error" message={error}/>}
    <div className="quick-reject-footer">
      <button type="button" className="text-button" disabled={busy} onClick={() => { anchor.focus({preventScroll:true}); onClose(true) }}>{tr('取消', 'Cancel')}</button>
      <button type="submit" className="primary compact" disabled={busy}>{busy ? tr('正在保存…', 'Saving…') : reason.trim() ? tr('确认不批准', 'Confirm rejection') : tr('无备注不批准', 'Reject without a note')}</button>
    </div>
  </form>, host)
}
