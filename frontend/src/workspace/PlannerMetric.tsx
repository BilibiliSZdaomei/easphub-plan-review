import { tr } from '../i18n'
import type { Notify } from '../ActionFeedback'
import { ReviewNudge } from '../plan/ReviewNudge'
import { reviewOutcome, reviewPercentage } from '../plan/workflow'
import { ratio } from '../releaseRate'
import type { BatchSummary } from './types'
import './planner.css'

export function PlannerMetric({ batch, own, notify }: { batch: BatchSummary; own: boolean; notify: Notify }) {
  const { reviewed, total } = batch.summary
  const first = batch.first_release
  const pending = batch.version === 1 && batch.state === 'IN_REVIEW' && total > 0 && reviewed === total
  const showProgress = own && ['SUBMITTED', 'IN_REVIEW'].includes(batch.state)
  if (!first && !pending && !showProgress) return null
  const passed = first?.released ?? reviewOutcome(batch.summary).approvedCount
  const known = first?.known ?? total
  return (
    <>
      {(first || pending) && (
        <div className="planner-metric" title={first ? tr(
          '按每种物料首次提交的放行结果计算，含例外批准。重提不重复计算。',
          'First submission per material, including exception approvals. Resubmissions are excluded.',
        ) : tr(
          '按当前逐行审核决定计算，含例外批准。终审或退回后显示实际首轮放行率。',
          'Based on line decisions, including exceptions. Actual releases are shown once the round closes.',
        )}>
          {first ? tr('首轮放行率', 'First-round release') : tr('首轮通过率（待终审）', 'First-round approvals (pending final review)')}
          <strong>{ratio(passed, known)}</strong>
          {known > 0 && <span>{passed} / {known} {tr('行', 'lines')}</span>}
        </div>
      )}
      {showProgress && <ReviewProgress batch={batch} notify={notify} />}
    </>
  )
}

function ReviewProgress({ batch, notify }: { batch: BatchSummary; notify: Notify }) {
  const { reviewed, total } = batch.summary
  const percent = reviewPercentage(reviewed, total)
  const label = tr('复审进度', 'Review progress')
  return (
    <div className="planner-metric" data-complete={total > 0 && reviewed === total || undefined}>
      {label}
      <progress aria-label={label} aria-valuetext={percent + ' · ' + reviewed + '/' + total}
        value={reviewed} max={total || 1} />
      <strong>{percent}</strong>
      <span>{reviewed} / {total}</span>
      {batch.review_nudge && (
        <ReviewNudge key={batch.current_id} version={batch.current_id} revision={batch.revision}
          title={batch.title} reviewer={batch.reviewer_name} status={batch.review_nudge} disabled={false} notify={notify} />
      )}
    </div>
  )
}
