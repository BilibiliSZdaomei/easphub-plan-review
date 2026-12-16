import { tr } from '../i18n'
import type { Notify } from '../ActionFeedback'
import { ReviewNudge } from '../plan/ReviewNudge'
import { reviewPercentage } from '../plan/workflow'
import { ratio } from '../releaseRate'
import type { BatchSummary } from './types'
import './planner.css'

export function PlannerMetric({ batch, own, notify }: { batch: BatchSummary; own: boolean; notify: Notify }) {
  if (batch.first_release) {
    const { released, known } = batch.first_release
    return (
      <div className="planner-metric" title={tr(
        '按每种物料首次提交的放行结果计算，含例外批准。重提不重复计算。',
        'First submission per material, including exception approvals. Resubmissions are excluded.',
      )}>
        {tr('首轮放行率', 'First-round release')}
        <strong>{ratio(released, known)}</strong>
        {known > 0 && <span>{released} / {known} {tr('行', 'lines')}</span>}
      </div>
    )
  }
  if (!own || !['SUBMITTED', 'IN_REVIEW'].includes(batch.state)) return null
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
