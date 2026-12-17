// A click can finish between two paints. Keep a short visual receipt on the
// activated control, independently of the command's network or business result.
export function installControlFeedback() {
  const instant = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)')
  let fade: Animation | undefined
  let marked: HTMLElement | undefined
  let timer: number | undefined

  function clear() {
    fade?.cancel()
    fade = undefined
    marked?.removeAttribute('data-control-activated')
    marked = undefined
    window.clearTimeout(timer)
  }

  function activate(event: MouseEvent) {
    if (!event.isTrusted || event.button !== 0 || !(event.target instanceof Element)) return
    const control = event.target.closest<HTMLElement>('button, a[href], summary, [role="button"], input[type="submit"], input[type="button"]')
    if (!control || control.closest(':disabled, [aria-disabled="true"], [inert], [hidden], .ea-nav-backdrop')) return
    clear()
    // Selection and quick decisions have their own feedback. A repeated click
    // on a newly exposed row may be ignored and should never flash as a save.
    if (control.matches('.stats-strip > button, .review-category button, .quick-row-actions button')) return
    if (instant.matches || !control.animate) {
      marked = control
      control.setAttribute('data-control-activated', '')
      timer = window.setTimeout(clear, 180)
      return
    }
    // Add to the current shadow so selected tabs, card elevation and focus
    // outlines survive. This never takes over a component's own animation.
    fade = control.animate([
      {boxShadow:'var(--ea-control-press)'},
      {boxShadow:'inset 0 0 0 100vmax transparent'},
    ], {duration:240, easing:'ease-out', composite:'add'})
    fade.id = 'ea-control-activation'
    const receipt = fade
    receipt.onfinish = () => { if (fade === receipt) fade = undefined }
  }

  document.addEventListener('click', activate, {capture:true, passive:true})
  return () => {
    document.removeEventListener('click', activate, true)
    clear()
  }
}
