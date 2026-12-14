import { useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import { tr } from '../i18n'
import './tool-menu.css'

type Props = {
  label: string
  description?: string
  trigger: ReactNode
  kind: 'actions' | 'filters' | 'view' | 'progress' | 'dates' | 'notifications'
  children: (close: () => void) => ReactNode
  disabled?: boolean
  active?: boolean
}

// A single anchored tool panel for regular and focus mode. Portals avoid clipping by the grid.
export function ToolMenu({ label, description, trigger, kind, children, disabled, active }: Props) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const anchor = useRef<HTMLButtonElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  function close() {
    setOpen(false)
    anchor.current?.focus({ preventScroll: true })
  }
  useLayoutEffect(() => {
    const button = anchor.current
    const panel = surface.current
    if (!open || !button || !panel) return
    const place = () => {
      const rect = button.getBoundingClientRect()
      const height = document.documentElement.clientHeight
      const width = document.documentElement.clientWidth
      if (rect.bottom < 0 || rect.top > height) {
        setOpen(false)
        return
      }
      const bottom = height - rect.bottom - 16
      const above = bottom < 290 && rect.top > bottom
      const room = above ? rect.top - 16 : bottom
      const start = kind === 'filters' || kind === 'dates' ? rect.left : rect.right - panel.offsetWidth
      panel.style.left = Math.max(8, Math.min(width - panel.offsetWidth - 8, start)) + 'px'
      if (kind === 'dates') {
        const available = height - 16
        panel.style.maxHeight = available + 'px'
        const y =
          rect.bottom + panel.offsetHeight <= height - 15
            ? rect.bottom + 7
            : rect.top - panel.offsetHeight >= 15
              ? rect.top - panel.offsetHeight - 7
              : Math.min(rect.bottom + 7, height - panel.offsetHeight - 8)
        panel.style.top = Math.max(8, y) + 'px'
        return
      }
      panel.style.maxHeight = Math.max(110, room) + 'px'
      panel.style.top = (above ? Math.max(8, rect.top - panel.offsetHeight - 7) : rect.bottom + 7) + 'px'
    }
    const dismiss = (event: Event) => {
      const target = event.target as Node
      if (!button.contains(target) && !panel.contains(target)) setOpen(false)
    }
    place()
    panel.focus({ preventScroll: true })
    const observer = new ResizeObserver(place)
    observer.observe(panel)
    observer.observe(button)
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    document.addEventListener('pointerdown', dismiss, true)
    document.addEventListener('focusin', dismiss)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
      document.removeEventListener('pointerdown', dismiss, true)
      document.removeEventListener('focusin', dismiss)
    }
  }, [open, kind])
  return (
    <>
      <button
        type="button"
        className={kind === 'notifications' ? 'inbox-bell' : 'plan-tool-trigger tool-' + kind}
        disabled={disabled}
        title={description ? label + ' · ' + description : label}
        aria-label={label}
        aria-description={description}
        aria-haspopup="dialog"
        aria-controls={open ? id : undefined}
        aria-expanded={open}
        data-active={active || undefined}
        ref={anchor}
        onClick={() => setOpen((v) => !v)}
      >
        {trigger}
      </button>
      {open &&
        createPortal(
          <div
            ref={surface}
            id={id}
            role="dialog"
            aria-label={label}
            tabIndex={-1}
            className={'plan-flyout flyout-' + kind}
            onKeyDown={(event) => {
              if (event.key === 'Escape' && !event.nativeEvent.isComposing && !event.defaultPrevented) {
                event.preventDefault()
                event.stopPropagation()
                const nested =
                  event.target instanceof Element
                    ? event.target.closest<HTMLDetailsElement>('details[open]')
                    : null
                if (nested) {
                  nested.open = false
                  nested.querySelector('summary')?.focus({ preventScroll: true })
                } else close()
              }
            }}
          >
            {kind !== 'actions' && kind !== 'notifications' && (
              <div className="plan-flyout-heading">
                <strong>{label}</strong>
                <button
                  type="button"
                  className="icon-button"
                  aria-label={tr('关闭', 'Close')}
                  onClick={close}
                >
                  <X size={16} />
                </button>
              </div>
            )}
            {children(close)}
          </div>,
          document.body,
        )}
    </>
  )
}
