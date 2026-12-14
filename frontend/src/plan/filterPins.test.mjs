import assert from 'node:assert/strict'
import test from 'node:test'
import {
  defaultPins,
  pinKey,
  pinLayout,
  readPins,
  shortcutActive,
  stageAction,
  updatePins,
} from './filterPins.ts'

const tabs = ['all', 'attention', 'turnover', 'BELOW', 'EXEMPT', 'pending', 'reviewed', 'air'].map((key) => ({
  key,
  label: key,
  count: 0,
}))
const defaults = ['all', 'pending', 'attention']
const layout = (p, items = tabs) => pinLayout(items, defaults, p)
const ids = (p, items) => layout(p, items).visible.map((i) => i.key)
const save = (p, keys, items) => updatePins(p, layout(p, items).choices, defaults, new Set(keys))

test('filter shortcuts retain stage defaults and keep All available', () => {
  assert.deepEqual(ids(defaultPins), defaults)
  assert.deepEqual(ids(save(defaultPins, [])), ['all'])
  const pin = save(defaultPins, ['pending', 'air', 'BELOW', 'reviewed'])
  assert.deepEqual(ids(pin), ['all', 'pending', 'BELOW', 'reviewed', 'air'])
  assert.equal(layout(pin).extraCount, 3)
  assert.deepEqual(ids({ ...pin, folded: true }), ['all', 'pending'])
  assert.deepEqual(ids(save(pin, defaults)), defaults)
})

test('an unavailable category stays pinned on plans that support it', () => {
  const pin = save(defaultPins, ['pending', 'turnover', 'attention'])
  const older = tabs.filter((t) => t.key !== 'turnover')
  assert.deepEqual(ids(pin, older), defaults)
  assert.deepEqual(ids(save(pin, ['attention', 'air'], older)), ['all', 'attention', 'turnover', 'air'])
})

test('pin preferences are scoped by user and role and tolerate invalid or missing storage', () => {
  assert.notEqual(pinKey('one', true), pinKey('two', true))
  assert.notEqual(pinKey('one', true), pinKey('one', false))
  for (const data of [null, '{', '[]', '{"added":["air"],"hidden":[2]}']) {
    assert.deepEqual(ids(readPins(data)), defaults)
  }
  const pin = { ...save(defaultPins, ['EXEMPT']), folded: true }
  assert.deepEqual(readPins(JSON.stringify(pin)), pin)
})

test('review counts toggle only their own stage and keep the category when cleared', () => {
  for (const key of ['all', 'attention', 'delay', 'BELOW', 'air', 'abc:A', 'modified', 'ERROR']) {
    for (const stage of ['pending', 'reviewed']) {
      const code = key === 'all' ? stage : key + '/' + stage
      assert.deepEqual(stageAction(key, stage, key), { pressed: false, next: code })
      assert.deepEqual(stageAction(key, stage, code), { pressed: true, next: key })
      assert.equal(stageAction(key, stage, key + '/' + stage).next, key)
      assert.ok(shortcutActive({ key, progress: { reviewed: 0, pending: 0 } }, code))
      assert.ok(!shortcutActive({ key }, code))
    }
  }
  assert.deepEqual(stageAction('BELOW', 'pending', 'BELOW/reviewed'), {
    pressed: false,
    next: 'BELOW/pending',
  })
})

test('folding the active category leaves its stage available via the menu, without matching All', () => {
  const items = tabs.map((tab) => ({ ...tab, progress: { reviewed: 7, pending: 2 } }))
  const pins = save(defaultPins, ['attention', 'BELOW'], items)
  const active = (p, filter) => layout(p, items).visible.some((t) => shortcutActive(t, filter))
  assert.ok(active(pins, 'BELOW/pending'))
  assert.ok(!active({ ...pins, folded: true }, 'BELOW/pending'))
  assert.ok(active(pins, 'reviewed'))
  assert.ok(!active(pins, 'any:BELOW,air/pending'))
})
