import { useLayoutEffect, useRef, type RefObject } from 'react'

export const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)')
export function allowMotion() {
  return !document.hidden && !reduceMotion.matches && typeof Element.prototype.animate === 'function'
}

// Only observe accessibility settings while an effect is active.
export function playMotion(target: Element, frames: Keyframe[], options: KeyframeAnimationOptions) {
  if (!allowMotion()) return
  const animation = target.animate(frames, options)
  const cancel = () => animation.cancel()
  const clear = () => reduceMotion.removeEventListener('change', cancel)
  reduceMotion.addEventListener('change', cancel)
  animation.finished.then(clear, clear)
  return animation
}

// Only the decoration moves. A wrapped tab starts a new line instead of
// travelling across the text on its way to the new selection.
export function moveIndicator(previous: Element | null, current: Element | null, kind: 'tab' | 'page') {
  if (
    !current ||
    !previous?.isConnected ||
    previous === current ||
    !allowMotion() ||
    !('KeyframeEffect' in window && 'pseudoElement' in KeyframeEffect.prototype)
  )
    return
  const from = previous.getBoundingClientRect()
  const to = current.getBoundingClientRect()
  const dx = from.left - to.left,
    dy = from.top - to.top
  const tab = kind === 'tab'
  if (!from.width || !to.width || (tab && Math.abs(dy) > 3)) return
  const transform = tab
    ? 'translateX(' + (dx + (from.width - to.width) / 2) + 'px) scaleX(' + from.width / to.width + ')'
    : 'translate(' + dx + 'px,' + dy + 'px) scaleY(.75)'
  return playMotion(current, [{ transform }, { transform: 'none' }], {
    pseudoElement: tab ? '::after' : '::before',
    duration: 220,
    easing: 'cubic-bezier(.2,.8,.22,1)',
  })
}

// The page heading enters on mount. Never transform the main scroll surface,
// which also contains sticky controls and fixed popovers.
export function useWorkspaceMotion(main: RefObject<HTMLElement | null>, destination: string | null) {
  const selected = useRef<HTMLElement | null>(null)
  useLayoutEffect(() => {
    const previous = selected.current
    const current =
      main.current
        ?.closest('.app-shell')
        ?.querySelector<HTMLElement>('.main-nav nav button[aria-current="page"]') ?? null
    selected.current = current
    if (!destination) return
    const animation = moveIndicator(previous, current, 'page')
    return () => animation?.cancel()
  }, [destination, main])
}
