export type PlanDestination =
  | { section: 'released' | 'returned' | 'notice' | 'round'; round: string; files?: boolean }
  | { section: 'material'; round: string; code: string }

export type PlanDialog =
  | ''
  | 'rename'
  | 'country'
  | 'submit'
  | 'transfer'
  | 'rejectPlan'
  | 'finalize'
  | 'return'
  | 'basis'
  | 'add'
  | 'import'
  | 'files'
  | 'review'
  | 'resetReview'
  | 'reason'
  | 'delete'
  | 'copy'
  | 'void'

type Round = {
  state: string
  owner: string
  previous_owner?: boolean
  reviewer_id: string | null
}

// The queue only lists current rounds. A deep link can also open a historical one.
export function reviewAccess(round: Round | null, userId: string, reviewer: boolean, current = true) {
  const reviewStage = current && !!round && ['SUBMITTED', 'IN_REVIEW'].includes(round.state)
  const eligible = reviewStage && reviewer && !round.previous_owner && round.owner !== userId
  const canClaim = eligible && !round.reviewer_id
  const reviewing = eligible && round.reviewer_id === userId
  return { reviewStage, eligible, canClaim, reviewing }
}

export type ReviewCursor = {
  id: string
  revision: number
  state: string
  batch_current_id: string
  batch_state: string
  batch_title?: string
  batch_warehouse?: string
}

export type ReviewHead = Pick<ReviewCursor, 'revision' | 'batch_title' | 'batch_warehouse'> & { current_id: string }

// Returning creates a new draft. Submitting that draft changes its revision, not its id.
export function followsWorkflow(round: ReviewCursor | null) {
  return (
    !!round &&
    round.id === round.batch_current_id &&
    round.batch_state !== 'VOID' &&
    ['DRAFT', 'SUBMITTED', 'IN_REVIEW'].includes(round.state)
  )
}

export function syncTarget(round: ReviewCursor, head: ReviewHead) {
  if (followsWorkflow(round)) {
    if (head.current_id !== round.id) return head.current_id
    if (head.revision > round.revision) return round.id
  }
  // An administrator can correct a label even on a closed plan. A reader
  // looking at history must stay on the selected round.
  if ((head.batch_title !== undefined && head.batch_title !== round.batch_title) ||
      (head.batch_warehouse !== undefined && head.batch_warehouse !== round.batch_warehouse)) return round.id
  return null
}

export type ReviewCounts = {
  total: number
  reviewed: number
  review_approved?: number
  review_exception?: number
  rejected: number
  return_marked: number
}

// One decimal for fractional progress. Only the last saved decision can yield 100%.
export function reviewPercentage(reviewed: number, total: number): string {
  if (!total || !reviewed) return '0%'
  if (reviewed === total) return '100%'
  const raw = (100 * reviewed) / total
  if (raw < 0.1) return '<0.1%'
  if (raw > 99.9) return '>99.9%'
  return Math.round(raw * 10) / 10 + '%'
}

// Keep the toolbar, final review explanation and confirmation dialog on the same totals.
export function reviewOutcome(counts: ReviewCounts) {
  const progress = {
    total: counts.total,
    reviewed: counts.reviewed,
    pending: counts.total - counts.reviewed,
    approved: counts.review_approved ?? 0,
    exception: counts.review_exception ?? 0,
    rejected: counts.rejected,
    returned: counts.return_marked,
  }
  const approvedCount = progress.approved + progress.exception
  const rejectedCount = progress.rejected + progress.returned
  const splitReady =
    approvedCount > 0 && rejectedCount > 0 && progress.total === approvedCount + rejectedCount
  const allApproved = progress.total > 0 && approvedCount === progress.total && rejectedCount === 0
  return { approvedCount, rejectedCount, splitReady, allApproved, progress }
}

export type ReviewTotals = ReturnType<typeof reviewOutcome>['progress']
export type Handoff = {
  id: string
  at: string
  sender: string
  recipient: string
  progress: ReviewTotals | null
}
