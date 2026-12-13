import { Check, ChevronRight } from 'lucide-react'
import { FormEvent, useEffect, useRef, useState } from 'react'
import { api, flagLabels, reasonLabel, reasonLabels } from './api'
import { systemText, tr } from './i18n'
import { planMessage } from './planMessages'
import RejectionReasonEditor from './RejectionReasonEditor'
import ReviewPendingLabel from './ReviewPendingLabel'
import { TrialComparison, type RowDetails } from './RowEvidence'
import { Notice } from './ui'

export function ReasonOptions({ current }: { current?: string }) {
  return (
    <>
      {current && !reasonLabels.has(current) && <option value={current}>{current}</option>}
      {Array.from(reasonLabels, ([code]) => (
        <option key={code} value={code}>
          {reasonLabel(code)}
        </option>
      ))}
    </>
  )
}

export default function ReviewForm({
  flags,
  exceptionCount,
  onConfirm,
  onDirty,
  hasNext = false,
  previous,
  trialPath,
  row,
}: {
  row?: RowDetails
  previous?: any
  trialPath?: string
  flags: string[]
  exceptionCount: number
  onDirty?: (v: boolean) => void
  hasNext?: boolean
  onConfirm: (v: any, next: boolean) => Promise<void>
}) {
  const initialDecision = ['REJECTED', 'RETURNED'].includes(previous?.status) ? 'REJECTED' : 'APPROVED'
  const [decision, setDecision] = useState(initialDecision),
    [reasonCode, setReasonCode] = useState(previous?.reason_code || '')
  const [approvalReason, setReason] = useState(initialDecision === 'APPROVED' ? previous?.reason || '' : '')
  const [rejectReason, setRejectReason] = useState(
    initialDecision === 'REJECTED' ? previous?.reason || '' : '',
  )
  const reason = decision === 'REJECTED' ? rejectReason : approvalReason
  const [acks, setAcks] = useState<string[]>(previous?.ack_flags || []),
    [air, setAir] = useState(!!previous?.air_confirmed),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('')
  const initialSea = String(previous?.adjusted_plan ?? '')
  const [adjusted, setAdjusted] = useState(initialSea),
    [trial, setTrial] = useState({
      value: initialSea,
      message: previous?.adjusted_advice || '',
      impact: row?.quantity_context?.trial,
    })
  useEffect(() => {
    if (!trialPath || !adjusted || adjusted === initialSea) return
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      try {
        const result = await api(trialPath, { adjusted_plan: adjusted }, 'POST', undefined, controller.signal)
        if (!controller.signal.aborted) {
          window.dispatchEvent(new Event('review-trial'))
          setTrial({ value: adjusted, message: result.advice || '', impact: result.impact })
        }
      } catch (err: any) {
        if (!controller.signal.aborted) setTrial({ value: adjusted, message: err.message, impact: undefined })
      }
    }, 180)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [trialPath, adjusted, initialSea])
  const trialMessage =
    adjusted === initialSea ? previous?.adjusted_advice : trial.value === adjusted ? trial.message : ''
  const dirty =
    adjusted !== initialSea ||
    decision !== initialDecision ||
    reasonCode !== (previous?.reason_code || '') ||
    reason !== (previous?.reason || '') ||
    air !== !!previous?.air_confirmed ||
    acks.length !== (previous?.ack_flags?.length || 0) ||
    acks.some((f) => !previous?.ack_flags?.includes(f))
  useEffect(() => {
    onDirty?.(dirty)
    return () => onDirty?.(false)
  }, [dirty, onDirty])
  const rejected = decision === 'REJECTED'
  const mismatch =
    !!row && !!trialPath && adjusted !== '' && Number(adjusted) !== Number(row.input.sea_plan_qty)
  const releaseHint =
    mismatch && !rejected && row
      ? ' · ' +
        tr('批准', 'Approve') +
        ' ' +
        (row.input.sea_plan_qty ?? '—') +
        ' ' +
        (row.quantity_context?.unit || '')
      : ''
  const saving = useRef(false)
  const [savingNext, setSavingNext] = useState(false)
  async function confirm(e: FormEvent) {
    e.preventDefault()
    if (saving.current) return
    saving.current = true
    const next = ((e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement)?.value === 'next'
    setSavingNext(next)
    setBusy(true)
    setError('')
    try {
      await onConfirm(
        {
          ...(trialPath && adjusted !== initialSea ? { adjusted_plan: adjusted || null } : {}),
          decision,
          reason: reason.trim(),
          reason_code: !rejected && exceptionCount ? reasonCode : '',
          ack_flags: rejected ? [] : acks,
          air_confirmed: !rejected && air,
        },
        next,
      )
    } catch (e: any) {
      setError(e.message)
    } finally {
      saving.current = false
      setBusy(false)
    }
  }
  return (
    <form data-usage-target="save" className="review-form" onSubmit={confirm}>
      {error && <Notice message={error} tone="error" />}
      {flags.length > 0 && <p className="muted">{flags.map((f) => flagLabels[f] || f).join(' · ')}</p>}
      {trialPath && (
        <details className="adjustment" open={initialSea ? true : undefined}>
          <summary>{tr('试算海运数量', 'Try a different sea quantity')}</summary>
          <label>
            {tr('调整后海运量', 'Trial sea quantity')} ({row?.quantity_context?.unit || 'pcs'})
            <input
              aria-label={tr('调整后海运量', 'Trial sea quantity')}
              type="number"
              min="0"
              step="any"
              value={adjusted}
              onChange={(e) => setAdjusted(e.target.value)}
            />
          </label>
          {adjusted !== '' && <output aria-live="polite">{planMessage(trialMessage || '')}</output>}
          <small>{tr('放行按本次申报数量。', 'Release uses the submitted quantities.')}</small>
        </details>
      )}
      {mismatch && row && (
        <TrialComparison
          row={row}
          adjusted={adjusted}
          rejected={rejected}
          impact={
            adjusted === initialSea
              ? row.quantity_context?.trial
              : trial.value === adjusted
                ? trial.impact
                : undefined
          }
        />
      )}
      <fieldset className="review-outcomes">
        <legend>{systemText('本次决定')}</legend>
        <div>
          {[
            ['APPROVED', systemText('批准')],
            ['REJECTED', tr('不批准', 'Reject')],
          ].map(([value, label]) => (
            <label key={value} className={decision === value ? 'chosen' : ''}>
              <input
                type="radio"
                name="review-outcome"
                value={value}
                checked={decision === value}
                onChange={() => {
                  setDecision(value)
                  setError('')
                }}
              />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      {!rejected && exceptionCount > 0 && (
        <p className="muted">
          {systemText('批准后，')}
          {exceptionCount} {systemText('行将记为例外批准。')}
        </p>
      )}
      {rejected ? (
        <>
          {row && (
            <button
              type="button"
              className="text-button"
              disabled={busy || !!rejectReason}
              onClick={() => {
                const r = row.result,
                  u = row.quantity_context?.unit || 'pcs'
                const stock =
                  r.future_qty == null ||
                  r.lower == null ||
                  r.upper == null ||
                  r.review_mode !== 'AUTO' ||
                  row.quantity_context?.inverted ||
                  r.data_status === 'ERROR'
                    ? tr('请核对库存依据和缺失项。', 'Please check the stock basis and missing inputs.')
                    : tr(
                        '未来库存 ' +
                          r.future_qty +
                          ' ' +
                          u +
                          '，参考区间 ' +
                          r.lower +
                          '–' +
                          r.upper +
                          ' ' +
                          u +
                          '。',
                        'Projected stock ' +
                          r.future_qty +
                          ' ' +
                          u +
                          ', reference range ' +
                          r.lower +
                          '–' +
                          r.upper +
                          ' ' +
                          u +
                          '. ',
                      )
                const quantity =
                  mismatch && Number(adjusted) >= 0 && Number.isFinite(Number(adjusted))
                    ? tr(
                        '请复核试算海运 ' + adjusted + ' ' + u + '，确认后修改申报。',
                        'Please check trial sea quantity ' + adjusted + ' ' + u + ' and revise if confirmed.',
                      )
                    : tr('请核对本次申报并补充依据。', 'Please check the request and provide your basis.')
                setRejectReason(stock + quantity)
              }}
            >
              {tr('按本行数据起草意见', 'Draft from line data')}
            </button>
          )}
          <RejectionReasonEditor value={rejectReason} onChange={setRejectReason} disabled={busy} />
        </>
      ) : (
        <details open={previous ? true : undefined}>
          <summary>{systemText('补充复审记录（选填）')}</summary>
          {exceptionCount > 0 && (
            <label>
              {systemText('原因类别')}
              <select value={reasonCode} onChange={(e) => setReasonCode(e.target.value)}>
                <option value="">{systemText('选填')}</option>
                <ReasonOptions current={reasonCode} />
              </select>
            </label>
          )}
          {flags
            .filter((f) => f !== 'AIR')
            .map((f) => (
              <label key={f} className="check-row">
                <input
                  type="checkbox"
                  checked={acks.includes(f)}
                  onChange={(e) => setAcks(e.target.checked ? [...acks, f] : acks.filter((x) => x !== f))}
                />
                <span>
                  {systemText('已核对')} {flagLabels[f]}
                </span>
              </label>
            ))}
          {flags.includes('AIR') && (
            <label className="check-row">
              <input type="checkbox" checked={air} onChange={(e) => setAir(e.target.checked)} />
              <span>{systemText('已单独确认空运必要性')}</span>
            </label>
          )}
          <label>
            {systemText('复审备注')}
            <textarea
              aria-label={systemText('复审备注')}
              maxLength={2000}
              rows={2}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
        </details>
      )}
      <div className="modal-actions">
        <button
          className={hasNext ? 'secondary' : 'primary'}
          disabled={busy}
          aria-busy={(busy && !savingNext) || undefined}
        >
          <ReviewPendingLabel busy={busy && !savingNext} waiting={systemText('正在保存…')}>
            <Check size={16} />
            {systemText('保存决定')}
            {releaseHint}
          </ReviewPendingLabel>
        </button>
        {hasNext && (
          <button
            className="primary"
            disabled={busy}
            aria-busy={(busy && savingNext) || undefined}
            value="next"
          >
            <ReviewPendingLabel busy={busy && savingNext} waiting={systemText('正在保存…')}>
              {systemText('保存并下一条')}
              {releaseHint}
              <ChevronRight size={16} />
            </ReviewPendingLabel>
          </button>
        )}
      </div>
    </form>
  )
}
