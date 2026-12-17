// Data keys are stable across locales, presets and column reordering.
export const CHECK_COLUMN = '@selection'
export const ACTION_COLUMN = '@actions'
export const TOOL_COLUMNS = [CHECK_COLUMN, ACTION_COLUMN]
export const tones = ['blue', 'teal', 'gold', 'orange', 'rose', 'violet'] as const
export type Tone = (typeof tones)[number]
export type Appearance = {
  frozen: string[]
  highlights: Record<string, Tone>
  // By default only review mode has a sticky action rail.
  actions?: boolean
}
export const appearanceKey = (owner: string) => 'plan-column-appearance-v1:' + owner

export function defaultAppearance(): Appearance {
  return { frozen: [CHECK_COLUMN, 'material_code', 'material_name'], highlights: {} }
}

export function readAppearance(raw: string | null): Appearance {
  try {
    const value = JSON.parse(raw || 'null')
    if (!Array.isArray(value?.frozen)) return defaultAppearance()
    const frozen = new Set<string>()
    for (const key of value.frozen) {
      if (typeof key === 'string' && key && key !== ACTION_COLUMN && key !== 'order_total') frozen.add(key)
    }
    const highlights = Object.fromEntries(
      Object.entries(value.highlights ?? {}).filter((pair): pair is [string, Tone] =>
        pair[0] !== 'order_total' && tones.includes(pair[1] as Tone),
      ),
    )
    return { frozen: [...frozen], highlights,
      ...(typeof value.actions === 'boolean' && { actions: value.actions }) }
  } catch {
    return defaultAppearance()
  }
}

export function setFrozen(current: Appearance, keys: string[], active: boolean): Appearance {
  const frozen = new Set(current.frozen)
  const next = { ...current }
  for (const key of keys) {
    if (key === ACTION_COLUMN) next.actions = active
    else if (active) frozen.add(key)
    else frozen.delete(key)
  }
  return { ...next, frozen: [...frozen] }
}

export function setTone(current: Appearance, keys: string[], tone?: Tone): Appearance {
  const highlights = { ...current.highlights }
  for (const key of keys) {
    if (tone) highlights[key] = tone
    else delete highlights[key]
  }
  return { ...current, highlights }
}

// Keep the underlying view order intact. Unfreezing restores each original slot.
export function partitionColumns(keys: string[], frozen: string[]) {
  const requested = new Set(frozen)
  const left = keys.filter((key) => requested.has(key))
  return { ordered: [...left, ...keys.filter((key) => !requested.has(key))], requested: left.length }
}

export function freezeLayout(
  keys: string[], requested: number, widths: Record<string, number>,
  check: number, actions: number, available: number, appearance: Appearance,
) {
  const checkPinned = check > 0 && appearance.frozen.includes(CHECK_COLUMN)
  const actionWanted = actions > 0 && (appearance.actions ?? actions > 48)
  const actionPinned = actionWanted && available >= (appearance.actions ? actions + check + 136 : 760)
  let left = checkPinned ? check : 0
  const total = keys.reduce((sum, key) => sum + widths[key], check + actions)
  // Keep a usable scrolling area. A wider viewport restores suspended pins automatically.
  const limit = total <= available ? available :
    Math.min(available * 0.65, available - (actionPinned ? actions : 0) - 144)
  let count = 0
  while (count < requested && left + widths[keys[count]] <= limit) {
    left += widths[keys[count]]
    count++
  }
  const suspended = requested - count + Number(actions > 0 && appearance.actions === true && !actionPinned)
  return { checkPinned, actionPinned, count, suspended }
}

// Move within one group without changing the other group's slots or losing hidden order.
export function moveColumn(
  keys: string[], frozen: string[], from: string, to: string, edge: 'before' | 'after',
) {
  const sameGroup = (key: string) => frozen.includes(key) === frozen.includes(from)
  if (from === to || !keys.includes(from) || !keys.includes(to) || !sameGroup(to)) return null
  const group = keys.filter((key) => sameGroup(key) && key !== from)
  group.splice(group.indexOf(to) + Number(edge === 'after'), 0, from)
  let index = 0
  const result = keys.map((key) => sameGroup(key) ? group[index++] : key)
  return result.some((key, i) => keys[i] !== key) ? result : null
}
