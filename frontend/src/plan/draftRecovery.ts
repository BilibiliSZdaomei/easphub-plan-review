export type QuantityEdits = Record<string, Record<string, string>>
export type DraftCopy = { revision: number; time: number; edits: QuantityEdits }
type Row = { id: string; input: Record<string, unknown> }
type Page = { revision: number; items: Row[] }
const quantities = ['sea_plan_qty', 'air_plan_qty']
export const retention = 24 * 60 * 60 * 1000

export function draftKey(owner: string, batch: string, version: string) {
  return ['plan', 'quantities', 'v1', owner, batch, version].join('.')
}

// A copy contains only the text of edited quantity inputs. Never persist a row, decision or note.
export function quantitiesOnly(edits: QuantityEdits): QuantityEdits {
  const result: QuantityEdits = Object.create(null)
  for (const [id, row] of Object.entries(edits)) {
    if (!/^[a-zA-Z0-9_-]+$/.test(id) || id in Object.prototype || !row) continue
    for (const field of quantities) {
      if (typeof row[field] === 'string') (result[id] ??= {})[field] = row[field]
    }
  }
  return result
}

export function parseCopy(raw: string, now: number): DraftCopy | null {
  try {
    const copy = JSON.parse(raw)
    if (
      !Number.isSafeInteger(copy?.revision) ||
      !Number.isSafeInteger(copy.time) ||
      copy.time > now ||
      now - copy.time >= retention
    )
      return null
    const edits = quantitiesOnly(copy.edits)
    return Object.keys(edits).length ? { edits, revision: copy.revision, time: copy.time } : null
  } catch {
    return null
  }
}

// Build one atomic undo step only after every row has been checked against the same revision.
export async function checkedQuantities(copy: DraftCopy, read: (ids: string[]) => Promise<Page>) {
  const ids = Object.keys(copy.edits)
  const updates: QuantityEdits = {}
  for (let i = 0; i < ids.length; i += 64) {
    const requested = ids.slice(i, i + 64)
    const data = await read(requested)
    if (data.revision !== copy.revision || data.items.length !== requested.length) throw Error('stale')
    for (const [at, row] of data.items.entries()) {
      if (row.id !== requested[at] || !row.input) throw Error('stale')
      for (const [name, value] of Object.entries(copy.edits[row.id])) {
        if (String(row.input[name] ?? '') !== value) (updates[row.id] ??= {})[name] = value
      }
    }
  }
  return updates
}
