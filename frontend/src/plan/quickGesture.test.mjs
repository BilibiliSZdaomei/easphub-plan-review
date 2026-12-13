import assert from 'node:assert/strict'
import test from 'node:test'
import { repeatsQuickPress } from './quickGesture.ts'

const first = { clientX: 832, clientY: 411, timeStamp: 1240, detail: 1 }
test('a double click stays a single decision even if the second target has changed', () => {
  assert.equal(repeatsQuickPress(null, first), false)
  assert.equal(repeatsQuickPress(first, { ...first, timeStamp: 1410, clientX: 834 }), true)
  assert.equal(repeatsQuickPress(first, { ...first, timeStamp: 1690, detail: 2 }), true)
})
test('fast clicks on different rows or buttons and separate key presses are intentional', () => {
  assert.equal(repeatsQuickPress(first, { ...first, clientY: 455, timeStamp: 1270 }), false)
  assert.equal(repeatsQuickPress(first, { ...first, clientX: 795, timeStamp: 1260 }), false)
  assert.equal(repeatsQuickPress(first, { ...first, detail: 0, timeStamp: 1260 }), false)
  assert.equal(repeatsQuickPress(first, { ...first, timeStamp: 1840 }), false)
})
