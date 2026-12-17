import assert from 'node:assert/strict'
import test from 'node:test'
import {
  ACTION_COLUMN, CHECK_COLUMN, appearanceKey, defaultAppearance, freezeLayout, moveColumn,
  partitionColumns, readAppearance, setFrozen, setTone,
} from './columnAppearance.ts'
import { viewColumns } from './tableViews.ts'

const code = 'material_code', name = 'material_name', type = 'material_type'
const fields = [code, name, 'status', type, 'sea_plan_qty', 'air_plan_qty']
const widths = Object.fromEntries(fields.map(key => [key, 150]))

test('keeps explicit empty choices and isolates account preferences', () => {
  assert.notEqual(appearanceKey('a'), appearanceKey('b'))
  for (const raw of [null, 'bad', '{}']) assert.deepEqual(readAppearance(raw), defaultAppearance())
  const none = setFrozen(defaultAppearance(), [code, name, CHECK_COLUMN, ACTION_COLUMN], false)
  assert.deepEqual(readAppearance(JSON.stringify(none)), { frozen: [], highlights: {}, actions: false })
  assert.deepEqual(readAppearance('{"frozen":[null,"m","m"],"highlights":{"a":"red","b":"rose"}}'),
    { frozen: ['m'], highlights: { b:'rose' } })
})

test('replaces name with type, preserves positions and tolerates a view missing type', () => {
  const next = setFrozen(setFrozen(defaultAppearance(), [name], false), [type], true)
  const { ordered, requested } = partitionColumns(fields, next.frozen)
  assert.deepEqual(ordered, [code, type, name, 'status', ...fields.slice(4)])
  assert.equal(requested, 2)
  assert.deepEqual(partitionColumns(fields.slice(0, 3), next.frozen), { ordered: fields.slice(0, 3), requested: 1 })
  assert.deepEqual(partitionColumns(fields, setFrozen(next, [type], false).frozen).ordered, fields)
  assert.deepEqual(defaultAppearance().frozen, [CHECK_COLUMN, code, name])
})

test('reorders in either group and keeps both identities visible without overriding the saved order', () => {
  const pins = [code, type]
  assert.equal(moveColumn(fields, pins, type, name, 'after'), null)
  const swapped = moveColumn(fields, pins, type, code, 'before')
  assert.deepEqual(partitionColumns(swapped, pins).ordered.slice(0, 2), [type, code])
  const layout = moveColumn(swapped, pins, name, 'status', 'after')
  assert.deepEqual(viewColumns({ preset:'custom', columns:layout }, fields.map(key => ({ key })), ''), layout)
  assert.deepEqual(partitionColumns(layout, pins).ordered.slice(0, 4), [type, code, 'status', name])
  assert.equal(moveColumn(fields, pins, code, undefined, 'after'), null)
})

test('multiple highlighted columns support independent edits, removal, save and restore', () => {
  const a = setTone(defaultAppearance(), [code, type, ACTION_COLUMN], 'blue')
  const b = setTone(setTone(a, [type], 'teal'), [code])
  assert.equal(a.highlights[code], 'blue')
  assert.deepEqual(readAppearance(JSON.stringify(b)).highlights, { [type]:'teal', [ACTION_COLUMN]:'blue' })
  assert.deepEqual(setTone(b, [type, ACTION_COLUMN]).highlights, {})
  assert.deepEqual(b.frozen, defaultAppearance().frozen)
})

test('reserves space while horizontally scrolling and automatically restores pins after resize', () => {
  const prefs = setFrozen(defaultAppearance(), [...fields, ACTION_COLUMN], true)
  const size = w => freezeLayout(fields, fields.length, widths, 38, 108, w, prefs)
  assert.deepEqual(size(500), { checkPinned:true, actionPinned:true, count:1, suspended:5 })
  assert.equal(size(220).count, 0)
  assert.equal(size(220).actionPinned, false)
  assert.equal(size(840).count, 3)
  assert.equal(size(1200).count, 6)
  assert.equal(size(1200).suspended, 0)
})

test('hidden pinned columns reserve no space and do not trigger a width warning', () => {
  const config = setFrozen(defaultAppearance(), [type, ACTION_COLUMN], true)
  const { ordered, requested } = partitionColumns([type, 'status'], config.frozen)
  assert.deepEqual(freezeLayout(ordered, requested, widths, 0, 0, 300, config),
    { checkPinned:false, actionPinned:false, count:1, suspended:0 })
})

test('selection and action gutters toggle independently even outside review mode', () => {
  const config = defaultAppearance()
  assert.equal(freezeLayout(fields, 2, widths, 0, 48, 900, config).actionPinned, false)
  assert.equal(freezeLayout(fields, 2, widths, 38, 108, 900, config).actionPinned, true)
  const noGutters = setFrozen(config, [CHECK_COLUMN, ACTION_COLUMN], false)
  assert.deepEqual(freezeLayout(fields, 2, widths, 38, 108, 900, noGutters),
    { checkPinned:false, actionPinned:false, count:2, suspended:0 })
  assert.equal(freezeLayout(fields, 2, widths, 0, 48, 900, setFrozen(config, [ACTION_COLUMN], true)).actionPinned, true)
})
