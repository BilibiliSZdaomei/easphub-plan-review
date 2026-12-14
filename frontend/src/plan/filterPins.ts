export type ReviewProgress = { reviewed: number; pending: number }
export type Shortcut = { key: string; label: string; count?: number; progress?: ReviewProgress }
export type FilterPins = { added: string[]; hidden: string[]; folded: boolean }

export const defaultPins: FilterPins = { added: [], hidden: [], folded: false }

// The table uses bare stage names for All. Keep category + stage filters scoped on a second click.
export function stageAction(key: string, stage: keyof ReviewProgress, selected: string) {
  const scoped = key + '/' + stage
  const filter = key === 'all' ? stage : scoped
  const pressed = selected === filter || selected === scoped
  return { pressed, next: pressed ? key : filter }
}

export function shortcutActive(item: Shortcut, selected: string) {
  return (
    item.key === selected ||
    (!!item.progress &&
      (stageAction(item.key, 'reviewed', selected).pressed ||
        stageAction(item.key, 'pending', selected).pressed))
  )
}

export function pinKey(owner: string, reviewing: boolean) {
  return 'plan-filter-pins-' + (reviewing ? 'review-' : 'plan-') + owner
}

export function readPins(value: string | null): FilterPins {
  if (!value) return defaultPins
  try {
    const pins = JSON.parse(value)
    const keys = (x: unknown) => Array.isArray(x) && x.every((k) => typeof k === 'string')
    if (keys(pins?.added) && keys(pins?.hidden)) {
      return { added: pins.added, hidden: pins.hidden, folded: pins.folded === true }
    }
  } catch {
    // A preference is optional even in a browser with limited storage.
  }
  return defaultPins
}

// Store differences from the stage defaults, so an unavailable category can return on another plan.
export function pinLayout(items: Shortcut[], primary: string[], pins: FilterPins) {
  const byKey = new Map(items.map((t) => [t.key, t]))
  const base = primary.map((key) => byKey.get(key)).filter((t) => t !== undefined)
  const extra = items.filter((t) => !primary.includes(t.key))
  const choices = [...base, ...extra].filter((t) => t.key !== 'all')
  const fixed = base.filter((t) => t.key === 'all' || !pins.hidden.includes(t.key))
  const additional = extra.filter((t) => pins.added.includes(t.key))
  const pinned = [...fixed, ...additional]
  return { choices, pinned, visible: pins.folded ? fixed : pinned, extraCount: additional.length }
}

export function updatePins(
  old: FilterPins,
  choices: Shortcut[],
  primary: string[],
  checked: Set<string>,
): FilterPins {
  const available = new Set(choices.map((t) => t.key))
  const added = old.added.filter((key) => !available.has(key))
  const hidden = old.hidden.filter((key) => !available.has(key))
  for (const { key } of choices) {
    if (primary.includes(key)) {
      if (!checked.has(key)) hidden.push(key)
    } else if (checked.has(key)) added.push(key)
  }
  return { added, hidden, folded: false }
}
