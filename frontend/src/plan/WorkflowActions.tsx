import { Ban, Check, CheckCheck, RotateCcw, Send } from 'lucide-react'
import { systemText, tr } from '../i18n'
import ReviewPendingLabel from '../ReviewPendingLabel'
import type { PlanDialog, reviewOutcome } from './workflow'

type Outcome = ReturnType<typeof reviewOutcome>

type Props = {
  editable: boolean
  reviewing: boolean
  canClaim: boolean
  busy: boolean
  claiming: boolean
  outcome: Outcome
  claim: () => void
  open: (action: PlanDialog) => void
}

export function WorkflowActions({
  editable,
  reviewing,
  canClaim,
  busy,
  claiming,
  outcome,
  claim,
  open,
}: Props) {
  const { progress, rejectedCount, approvedCount, splitReady, allApproved } = outcome
  return (
    <>
      {editable && (
        <button
          className="primary"
          disabled={busy || !progress.total}
          data-usage-target="submit"
          onClick={() => open('submit')}
        >
          <Send size={16} />
          {tr('提交复审', 'Submit for review')}
        </button>
      )}
      {canClaim && (
        <button className="primary" disabled={busy} aria-busy={claiming || undefined} onClick={claim}>
          <ReviewPendingLabel busy={claiming} waiting={tr('正在领取…', 'Claiming…')}>
            <Check size={16} />
            {tr('领取复审', 'Claim review')}
          </ReviewPendingLabel>
        </button>
      )}
      {reviewing && (
        <>
          <button
            className="secondary"
            disabled={busy}
            data-usage-target="transfer"
            onClick={() => open('transfer')}
          >
            {systemText('转交复审')}
          </button>
          {rejectedCount > 0 ? (
            !approvedCount && (
              <button
                className="secondary"
                disabled={busy}
                data-usage-target="reject"
                onClick={() => open('rejectPlan')}
              >
                <Ban size={16} />
                {tr('整单不批准', 'Reject plan')}
              </button>
            )
          ) : (
            <button
              className="primary"
              disabled={busy || !progress.total}
              data-usage-target="approve"
              onClick={() => open('finalize')}
            >
              <CheckCheck size={17} />
              {tr('整单通过', 'Approve plan')}
            </button>
          )}
          {!allApproved && (
            <button
              className={rejectedCount ? 'primary' : 'secondary'}
              disabled={busy}
              data-usage-target="return"
              onClick={() => open('return')}
            >
              <RotateCcw size={16} />
              {splitReady ? tr('放行并退回', 'Release and return') : systemText('退回计划')}
            </button>
          )}
        </>
      )}
    </>
  )
}

export function ReviewConsequences({ outcome }: { outcome: Outcome }) {
  const { progress, rejectedCount, approvedCount, splitReady, allApproved } = outcome
  return (
    <details className="qa-purpose qa-consequences">
      <summary>{tr('终审范围与可选操作', 'Final review options')}</summary>
      <ul>
        <li>
          {tr('整单通过', 'Approve entire plan')} ·{' '}
          {rejectedCount
            ? tr('存在不批准的行，暂不可用', 'Blocked by rejected lines')
            : tr(
                '未审 ' + progress.pending + ' 行将一并批准',
                'Also approves ' + progress.pending + ' pending lines',
              )}
        </li>
        <li>
          {tr('整版退回', 'Return entire round')} ·{' '}
          {splitReady
            ? tr('本轮已审完，需分批处理', 'All lines reviewed. Use partial release.')
            : allApproved
              ? tr('已全部批准', 'All approved')
              : tr('本版不新增放行，可修改重提', 'No new release. Revise and resubmit.')}
        </li>
        <li>
          {tr('放行并退回', 'Release and return')} ·{' '}
          {splitReady
            ? tr(
                '放行 ' + approvedCount + ' 行，退回 ' + rejectedCount + ' 行',
                'Release ' + approvedCount + ' and return ' + rejectedCount,
              )
            : tr('需全部审完且同时有批准和不批准', 'Requires all lines reviewed with mixed decisions')}
        </li>
        <li>
          {tr('整单不批准', 'Reject entire plan')} ·{' '}
          {rejectedCount && !approvedCount
            ? tr('终止本版，无新草稿或放行', 'Closes without a new draft or release')
            : tr('需有不批准行且无已批准行', 'Requires rejected lines and no approved lines')}
        </li>
      </ul>
    </details>
  )
}
