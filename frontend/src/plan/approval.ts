import { reviewOutcome, type ReviewCounts } from './workflow.ts'

export type ApprovalResult = {
  owner: string
  current_id: string
  state: string
  title: string
  summary: ReviewCounts
}

// A finished row counter or a release from an earlier round is not a final approval.
export function newApprovals(plans: readonly ApprovalResult[], userId: string, seen: Set<string>) {
  const fresh: ApprovalResult[] = []
  for (const plan of plans) {
    if (plan.owner !== userId || plan.state !== 'APPROVED' || !plan.current_id || seen.has(plan.current_id))
      continue
    if (plan.summary.reviewed !== plan.summary.total || !reviewOutcome(plan.summary).allApproved) continue
    seen.add(plan.current_id)
    fresh.push(plan)
  }
  return fresh
}
