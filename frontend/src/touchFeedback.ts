export function supportsTouchFeedback() {
  return typeof navigator.vibrate === 'function' && window.matchMedia('(pointer: coarse)').matches
}

const preferenceKey = (userId: string) => 'easphub.plan-review.haptics.' + userId

export function touchFeedbackEnabled(userId: string) {
  try { return localStorage.getItem(preferenceKey(userId)) === 'on' }
  catch { return false }
}

export function setTouchFeedback(userId: string, enabled: boolean) {
  try {
    if (enabled) localStorage.setItem(preferenceKey(userId), 'on')
    else localStorage.removeItem(preferenceKey(userId))
    return enabled
  } catch { return touchFeedbackEnabled(userId) }
}

export function signalWorkflowCompletion(userId: string) {
  if (!supportsTouchFeedback() || !touchFeedbackEnabled(userId) || document.hidden
      || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  try { navigator.vibrate(18) } catch { /* Device policy may disable vibration. */ }
}
