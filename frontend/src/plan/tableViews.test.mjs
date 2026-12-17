import assert from 'node:assert/strict'
import test from 'node:test'
import { editableQuantityField, draftOrderTotal, readView, viewColumns, viewPreferenceKey } from './tableViews.ts'

const quick = { preset: 'quick', columns: [] }
const full = { preset: 'all', columns: [] }
const custom = { preset: 'custom', columns: ['vehicle_model', 'material_name', 'on_hand_qty'] }
const storage = (values) => ({ getItem: (key) => JSON.stringify(values[key]) ?? null })

test('1217 keeps both indicators and three separate quantity columns together on a return', () => {
  const keys = ['sales_trend', 'sea_plan_qty', 'air_plan_qty', 'air_allowed',
    'adjusted_plan', 'adjusted_air', 'order_total']
  const catalog = keys.map((key) => ({ key, sheet: true }))
  for (const role of ['review', 'plan']) {
    assert.deepEqual(viewColumns(quick, catalog, '', role, true), ['material_code', 'material_name', ...keys])
  }
  assert.deepEqual(viewColumns(custom, catalog, '', 'plan', true), ['material_code', 'material_name'])
})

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

test('only legacy custom layouts showing the prior adjustment receive the two new columns', () => {
  const prior = { preset: 'custom', columns: ['material_name', 'adjusted_plan', 'lower'] }
  const legacy = { 'plan-columns-v4-a': prior }
  assert.deepEqual(readView('a', storage(legacy)).columns, [
    'material_name', 'adjusted_plan', 'adjusted_air', 'order_total', 'lower',
  ])
  assert.deepEqual(readView('a', storage({ 'plan-columns-v4-a': full })), full)
  assert.deepEqual(readView('a', storage({ ...legacy, [viewPreferenceKey('a')]: prior })), prior)
  assert.deepEqual(readView('a', storage({ 'plan-columns-v4-a': custom })), custom)
  const v3Columns = [{ key: 'adjusted_plan' }, { key: 'lower' }]
  assert.deepEqual(viewColumns(quick, v3Columns, '', 'review'), [
    'material_code', 'material_name', 'lower', 'adjusted_plan',
  ])
})

test('draft order preview uses latest edits and keeps explicit zero', () => {
  const base = { sea_plan_qty: '10', air_plan_qty: '2' }
  assert.equal(draftOrderTotal(base, {}, { air_plan_qty: '5' }), 15)
  assert.equal(draftOrderTotal(base, { adjusted_plan: '6' }, { air_plan_qty: '5' }), 11)
  assert.equal(draftOrderTotal(base, { adjusted_air: 0 }, { sea_plan_qty: '7' }), 7)
  assert.equal(draftOrderTotal(base, { adjusted_plan: '6', adjusted_air: '0' }, { sea_plan_qty: '1' }), 1)
  assert.equal(draftOrderTotal(base, {}, { sea_plan_qty: '', air_plan_qty: '0' }), 0)
  assert.equal(draftOrderTotal(base, {}, { sea_plan_qty: '', air_plan_qty: '' }), null)
  for (const bad of ['-2', 'NaN', '1e100', '2%']) {
    assert.equal(draftOrderTotal(base, {}, { air_plan_qty: bad }), null)
  }
})

test('returned plans lock original quantities and map each editor independently', () => {
  for (const [field, key] of [['sea_plan_qty', 'adjusted_plan'], ['air_plan_qty', 'adjusted_air']]) {
    assert.equal(editableQuantityField(field, false), field)
    assert.equal(editableQuantityField(key, false), undefined)
    assert.equal(editableQuantityField(field, true), undefined)
    assert.equal(editableQuantityField(key, true), field)
  }
  assert.equal(editableQuantityField('order_total', true), undefined)
})

test('both roles keep material identity and the relevant quantities in view', () => {
  const identity = ['material_code', 'material_name']
  const common = [...identity, 'status', 'sea_plan_qty', 'air_plan_qty']
  const review = ['lower', 'upper', 'adjusted_plan', 'adjusted_air', 'order_total', 'decision']
  const plan = ['future_qty', 'attention', 'reason']
  const columns = [...common, ...review, ...plan, 'on_hand_qty', 'vehicle_model', 'review_note'].map(
    (key) => ({ key, sheet: ['vehicle_model', 'on_hand_qty'].includes(key) }),
  )
  assert.deepEqual(viewColumns(quick, columns, '', 'review'), [...common, ...review])
  assert.deepEqual(viewColumns(quick, columns, '', 'plan'), [...common, ...plan])
  assert.deepEqual(viewColumns(quick, columns, '', 'plan', true),
    [...common, 'adjusted_plan', 'adjusted_air', 'order_total', ...plan])
  assert.deepEqual(viewColumns(custom, columns, '', 'plan', true), [...identity, 'vehicle_model', 'on_hand_qty'])
  assert.deepEqual(viewColumns(full, columns, ''), [...identity, 'on_hand_qty', 'vehicle_model'])
  assert.deepEqual(viewColumns(custom, columns, ''), [...identity, 'vehicle_model', 'on_hand_qty'])
})
