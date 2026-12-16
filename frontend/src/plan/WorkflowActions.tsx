import { ArrowRightLeft, Ban, Check, CheckCheck, RotateCcw, Send } from 'lucide-react'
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
            <ArrowRightLeft size={15} />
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
