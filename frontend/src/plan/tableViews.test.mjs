import assert from 'node:assert/strict'
import test from 'node:test'
import { readView, viewColumns, viewPreferenceKey } from './tableViews.ts'

const quick = { preset: 'quick', columns: [] }
const full = { preset: 'all', columns: [] }
const custom = { preset: 'custom', columns: ['vehicle_model', 'material_name', 'on_hand_qty'] }
const storage = (values) => ({ getItem: (key) => JSON.stringify(values[key]) ?? null })

test('an old full-sheet layout starts in essentials once and remembers an explicit change by account', () => {
  for (const preset of ['all', 'sheet']) {
    const legacy = { 'plan-columns-v3-a': { preset, columns: [] } }
    assert.deepEqual(readView('a', storage(legacy)), quick)
    const saved = storage({ ...legacy, [viewPreferenceKey('a')]: full })
    assert.deepEqual(readView('a', saved), full)
    assert.deepEqual(readView('b', saved), quick)
  }
})

test('existing custom and inventory layouts carry over without resetting columns', () => {
  for (const pref of [custom, { preset: 'inventory', columns: [] }]) {
    assert.deepEqual(readView('a', storage({ 'plan-columns-v3-a': pref })), pref)
  }
  assert.deepEqual(
    readView('a', storage({ [viewPreferenceKey('a')]: { ...quick, columns: custom.columns } })).columns,
    custom.columns,
  )
})

test('both roles keep material identity and the relevant quantities in view', () => {
  const identity = ['material_code', 'material_name']
  const common = [...identity, 'status', 'sea_plan_qty', 'air_plan_qty']
  const review = ['lower', 'upper', 'adjusted_plan', 'decision']
  const plan = ['future_qty', 'attention', 'reason']
  const columns = [...common, ...review, ...plan, 'on_hand_qty', 'vehicle_model', 'review_note'].map(
    (key) => ({ key, sheet: ['vehicle_model', 'on_hand_qty'].includes(key) }),
  )
  assert.deepEqual(viewColumns(quick, columns, '', 'review'), [...common, ...review])
  assert.deepEqual(viewColumns(quick, columns, '', 'plan'), [...common, ...plan])
  assert.deepEqual(viewColumns(full, columns, ''), [...identity, 'on_hand_qty', 'vehicle_model'])
  assert.deepEqual(viewColumns(custom, columns, ''), [...identity, 'vehicle_model', 'on_hand_qty'])
})
