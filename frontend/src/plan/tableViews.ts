const IDENTITY_COLUMNS = ['material_code', 'material_name']
const DEFAULT_COLUMNS = [
  ...IDENTITY_COLUMNS,
  'local_abc',
  'status',
  'sea_plan_qty',
  'air_plan_qty',
  'future_qty',
  'attention',
  'decision',
]
const INVENTORY_COLUMNS = [
  ...IDENTITY_COLUMNS,
  'on_hand_qty',
  'in_transit_qty',
  'on_order_qty',
  'open_order_net_qty',
  'net_supply_before_plan',
  'sea_plan_qty',
  'air_plan_qty',
  'future_qty',
  'lower',
  'upper',
  'm',
  'vehicle_parc',
  'on_hand_months',
  'future_days',
  'delay_replenishment',
  'turnover_warning',
]
const ALL_COLUMNS = [
  ...IDENTITY_COLUMNS,
  'material_abc',
  'open_order_net_qty',
  'net_supply_before_plan',
  'sea_plan_qty',
  'air_plan_qty',
  'future_qty',
  'lower',
  'upper',
  'status',
  'attention',
  'm',
  'pipeline_days',
  'future_days',
  'is_key_model',
  'avg_sales_3m',
  'avg_sales_6m',
  'fleet_qty',
  'future_fleet_qty',
  'turnover_warning',
  'vehicle_model',
  'vehicle_parc',
  'on_hand_months',
  'delay_replenishment',
  'advice',
  'source_note',
  'on_hand_qty',
  'in_transit_qty',
  'on_order_qty',
  'replacement_rate',
  'replacement_target',
  'sales_target',
  'decision',
  'reason',
  'air_reason',
  'override',
]

// The former combined quantity may still be in a user's saved layout.
const activeColumn = (key: unknown): key is string => typeof key === 'string' && key !== 'order_total'

function withMaterialColumns(columns: unknown): string[] {
  const saved = Array.isArray(columns)
    ? columns.filter(activeColumn)
    : DEFAULT_COLUMNS
  // Presets and older saved layouts originally included both identifiers.
  if (IDENTITY_COLUMNS.every((key) => saved.includes(key))) return [...new Set(saved)]
  return [...new Set([...IDENTITY_COLUMNS, ...saved])]
}

export type Column = { key: string; label: string; type: string; sheet?: boolean; english?: string }
export type ViewPreset = 'quick' | 'inventory' | 'all' | 'custom'
type ViewPreference = { preset: ViewPreset; columns: string[]; hiddenTools?: string[]; order?: string[] }

// Visibility changes keep the previous slots. A drag reorders just the visible slots.
export function customLayout(previous: string[], selected: string[], hiddenTools: string[], dragged = false): ViewPreference {
  const visible = new Set(selected)
  const slots = [...new Set([...previous, ...selected])]
  let index = 0
  const order = dragged ? slots.map(key => visible.has(key) ? selected[index++] : key) : slots
  return { preset: 'custom', columns: order.filter(key => visible.has(key)), order, hiddenTools }
}
export type Density = 'compact' | 'standard'
export function sameColumns(a: string[], b: string[]) {
  return a.length === b.length && a.every((key, index) => key === b[index])
}
export const viewPreferenceKey = (owner: string) => 'plan-columns-v6-' + owner

function expandAdjustment(columns: string[]) {
  // Expand the former single column once. Keep an intentionally hidden column hidden.
  if (columns.includes('adjusted_air')) return columns
  return columns.flatMap((k) => (k === 'adjusted_plan' ? [k, 'adjusted_air'] : [k]))
}

export function readView(owner: string, store?: Pick<Storage, 'getItem'>): ViewPreference {
  try {
    const storage = store ?? localStorage
    const preference = storage.getItem(viewPreferenceKey(owner))
    const splitQuantities = preference || storage.getItem('plan-columns-v5-' + owner)
    const previous = splitQuantities || storage.getItem('plan-columns-v4-' + owner)
    const current = JSON.parse(previous || storage.getItem('plan-columns-v3-' + owner) || 'null')
    // Start legacy sheet users on essentials once, preserving inventory and custom layouts.
    if (!previous && ['all', 'sheet'].includes(current?.preset)) return { preset: 'quick', columns: [] }
    if (
      current &&
      ['quick', 'inventory', 'all', 'custom'].includes(current.preset) &&
      Array.isArray(current.columns)
    ) {
      if (current.preset === 'custom' && current.columns.length && current.columns.every((k: string) => k === 'order_total'))
        return { preset: 'quick', columns: [] }
      current.columns = current.columns.filter(activeColumn)
      if (Array.isArray(current.order)) current.order = current.order.filter(activeColumn)
      // Before v6 the renderer restored both identifiers even when storage omitted one.
      // Migrate that layout once, then respect every explicit visibility choice.
      if (!preference && (current.columns.length || current.preset === 'custom')) {
        const columns = withMaterialColumns(current.columns)
        return { ...current, columns: splitQuantities ? columns : expandAdjustment(columns) }
      }
      if (!Array.isArray(current.hiddenTools)) delete current.hiddenTools
      if (!Array.isArray(current.order)) delete current.order
      return current
    }
    const old = withMaterialColumns(JSON.parse(storage.getItem('plan-columns-v2-' + owner) || 'null'))
    for (const [preset, keys] of [
      ['quick', DEFAULT_COLUMNS],
      ['inventory', INVENTORY_COLUMNS],
      ['all', ALL_COLUMNS],
    ] as const) {
      if (
        [[], ['local_abc'], ['open_order_net_qty'], ['net_supply_before_plan']].some((omit) => {
          const candidate = keys.filter((k) => !omit.includes(k))
          return preset === 'all'
            ? candidate.length === old.length && candidate.every((k) => old.includes(k))
            : sameColumns(old, candidate)
        })
      )
        return { preset: preset === 'all' ? 'quick' : preset, columns: [] }
    }
    return { preset: 'custom', columns: expandAdjustment(old) }
  } catch {
    return { preset: 'quick', columns: [] }
  }
}
export function editableQuantityField(key: string, returned: boolean) {
  if (returned) {
    if (key === 'adjusted_plan') return 'sea_plan_qty'
    if (key === 'adjusted_air') return 'air_plan_qty'
  } else if (key === 'sea_plan_qty' || key === 'air_plan_qty') return key
  return undefined
}

// Only preview the edited row. The server still owns the saved totals and stock assessment.
export function draftOrderTotal(
  declared: Record<string, unknown>,
  adjusted: Record<string, unknown>,
  edits: Record<string, string>,
) {
  const sea = edits.sea_plan_qty ?? adjusted.adjusted_plan ?? declared.sea_plan_qty ?? ''
  const air = edits.air_plan_qty ?? adjusted.adjusted_air ?? declared.air_plan_qty ?? ''
  if (sea === '' && air === '') return null
  const quantities = [Number(sea), Number(air)]
  if (quantities.some((n) => !Number.isFinite(n) || n < 0 || n > 1e12)) return null
  return quantities[0] + quantities[1]
}

export function viewColumns(
  pref: ViewPreference,
  catalog: Column[],
  currentBasis: string,
  role: 'review' | 'plan' | '' = '',
  returned = false,
) {
  const quick =
    role === 'review'
      ? ['status', 'sea_plan_qty', 'air_plan_qty', 'lower', 'upper', 'adjusted_plan', 'adjusted_air', 'decision']
      : role === 'plan'
        ? ['status', 'sea_plan_qty', 'air_plan_qty', 'future_qty', 'attention', 'reason']
        : DEFAULT_COLUMNS
  const keys = new Set(catalog.map((c) => c.key))
  let saved =
    pref.preset === 'all'
      ? catalog.filter((c) => c.sheet).map((c) => c.key)
      : pref.preset === 'quick'
        ? quick
        : pref.preset === 'inventory'
          ? INVENTORY_COLUMNS
          : pref.columns.map((k) =>
              ['net_supply_before_plan', 'open_order_net_qty'].includes(k) ? currentBasis : k,
            )
  if (pref.preset === 'quick' || pref.preset === 'inventory') {
    saved = saved.flatMap((key) => key === 'air_plan_qty' ? [key, 'air_allowed']
      : key === 'sea_plan_qty' ? ['sales_trend', key] : [key])
  }
  if (returned && pref.preset !== 'custom' && pref.preset !== 'all' && !saved.includes('adjusted_plan')) {
    const at = Math.max(saved.indexOf('air_plan_qty'), saved.indexOf('air_allowed')) + 1
    saved = [...saved.slice(0, at), 'adjusted_plan', 'adjusted_air', ...saved.slice(at)]
  }
  const available = saved.filter((k) => keys.has(k))
  return pref.preset === 'custom' ? [...new Set(available)] : withMaterialColumns(available)
}
