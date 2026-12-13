import { useLayoutEffect, useRef, type KeyboardEvent, type ComponentPropsWithoutRef } from 'react'
import { moveIndicator } from './motion'
import './motion-group.css'

// Animate just the selected button's decoration. The native controls stay in place,
// including when counts, translated labels or available space change.
export function MotionGroup({ className, children, onKeyDown, ...rest }: ComponentPropsWithoutRef<'div'>) {
  const group = useRef<HTMLDivElement>(null)
  const active = useRef<HTMLButtonElement | null>(null)
  const sliding = useRef<Animation | undefined>(undefined)
  useLayoutEffect(() => {
    const previous = active.current
    const current =
      group.current?.querySelector<HTMLButtonElement>(':scope > button[aria-pressed="true"]') ?? null
    if (previous === current) return
    active.current = current
    sliding.current?.cancel()
    sliding.current = moveIndicator(previous, current, 'tab')
  })
  useLayoutEffect(() => () => sliding.current?.cancel(), [])
  function navigate(event: KeyboardEvent<HTMLDivElement>) {
    onKeyDown?.(event)
    if (
      event.defaultPrevented ||
      event.nativeEvent.isComposing ||
      event.ctrlKey ||
      event.altKey ||
      event.metaKey
    )
      return
    if (!['Home', 'End', 'ArrowLeft', 'ArrowRight'].includes(event.key)) return
    const items = Array.from(
      event.currentTarget.querySelectorAll<HTMLButtonElement>(':scope > button[aria-pressed]:enabled'),
    ).filter((item) => item.getClientRects().length > 0)
    const i = items.indexOf(event.target as HTMLButtonElement)
    if (i < 0) return
    const step = event.key === 'ArrowLeft' ? -1 : 1
    const next =
      event.key === 'Home'
        ? items[0]
        : event.key === 'End'
          ? items[items.length - 1]
          : items[(i + step + items.length) % items.length]
    event.preventDefault()
    next.focus({ preventScroll: true })
    if (next.getAttribute('aria-pressed') !== 'true') next.click()
  }
  return (
    <div ref={group} className={'motion-group ' + className} role="group" {...rest} onKeyDown={navigate}>
      {children}
    </div>
  )
}
