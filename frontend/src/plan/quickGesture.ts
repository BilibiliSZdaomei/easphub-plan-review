type Press = { clientX: number; clientY: number; timeStamp: number; detail: number }

// A saved row can disappear between the two clicks of a double-click.
// Group by pointer position, not row id. A deliberate move to another
// button and a fresh keyboard activation must still work immediately.
export function repeatsQuickPress(previous: Press | null, current: Press) {
  if (!previous || !previous.detail || !current.detail) return false
  const elapsed = current.timeStamp - previous.timeStamp
  return (
    elapsed >= 0 &&
    (elapsed < 350 || current.detail > 1) &&
    Math.hypot(current.clientX - previous.clientX, current.clientY - previous.clientY) <= 5
  )
}
