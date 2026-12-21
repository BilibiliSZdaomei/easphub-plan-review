import assert from 'node:assert/strict'
import test from 'node:test'
import { quickReviewNotes } from './quickReviewNotes.ts'

test('a second click uses the latest edit even without a parent render', () => {
  const notes = new Map()
  const row = quickReviewNotes(notes, 'version-a')
  const editor = quickReviewNotes(notes, 'version-a')
  editor.rememberReason('item', '库存')
  editor.rememberReason('item', '库存充足，请核实')
  const queued = row.readReason('item')
  assert.equal(queued, '库存充足，请核实')
  editor.rememberReason('item', '')
  assert.equal(row.readReason('item'), '')
  assert.equal(queued, '库存充足，请核实')
  assert.equal(notes.size, 0)
})

test('dismiss and reopen keep drafts separate across rows and versions', () => {
  const notes = new Map()
  const first = quickReviewNotes(notes, 'one')
  first.rememberReason('A', '  note  ')
  first.rememberReason('B', 'another')
  const next = quickReviewNotes(notes, 'two')
  assert.equal(next.readReason('A'), '')
  next.rememberReason('A', 'new version')
  const reopened = quickReviewNotes(notes, 'one')
  assert.equal(reopened.readReason('A'), '  note  ')
  reopened.rememberReason('A', '')
  assert.equal(first.readReason('A'), '')
  assert.equal(first.readReason('B'), 'another')
  assert.equal(next.readReason('A'), 'new version')
})
