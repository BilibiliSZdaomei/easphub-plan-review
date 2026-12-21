// Only a denied read of the plan itself establishes loss of access. A failed
// action, an interrupted request or a stale revision is not sufficient.
export function accessLost(error: unknown) {
  return error instanceof Error && 'status' in error && (error.status === 403 || error.status === 404)
}

export type PlanLabel = { id: string; title: string; warehouse: string }
export type VisibilityResult = { visible_ids: string[]; labels?: Record<string, Omit<PlanLabel, 'id'>> }

export function labelsChanged(expected: PlanLabel[], result: VisibilityResult) {
  return expected.some(plan => {
    const actual = result.labels?.[plan.id]
    return actual && (actual.title !== plan.title || actual.warehouse !== plan.warehouse)
  })
}

export async function missingPlanIds(
  ids: string[],
  read: (page: string[]) => Promise<VisibilityResult>,
) {
  const missing = new Set<string>()
  const unique = [...new Set(ids)]
  for (let n = 0; n < unique.length; n += 100) {
    const page = unique.slice(n, n + 100)
    const result = await read(page)
    if (!Array.isArray(result.visible_ids)) throw new Error('Invalid plan visibility response')
    const visible = new Set(result.visible_ids)
    for (const id of page) if (!visible.has(id)) missing.add(id)
  }
  return missing
}
