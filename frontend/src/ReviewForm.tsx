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
  airHold = false,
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
  airHold?: boolean
  onConfirm: (v: any, next: boolean) => Promise<void>
}) {
  const airStatus = (row?.result as any)?.air_allowed
  const restricted = Number(row?.input.air_plan_qty) > 0 && ['否', '冲突'].includes(airStatus)
  const blocked = airHold || restricted
  const verifyAir = Number(row?.input.air_plan_qty) > 0 && airStatus === '无数据'
  const initialDecision = ['REJECTED', 'RETURNED'].includes(previous?.status) ? 'REJECTED' : blocked ? '' : 'APPROVED'
  const [decision, setDecision] = useState(initialDecision),
    [reasonCode, setReasonCode] = useState(previous?.reason_code || '')
  const [approvalReason, setReason] = useState(initialDecision === 'APPROVED' ? previous?.reason || '' : '')
  const [rejectReason, setRejectReason] = useState(
    initialDecision === 'REJECTED' ? previous?.reason || '' : '',
  )
  const reason = decision === 'REJECTED' ? rejectReason : approvalReason
  const [acks, setAcks] = useState<string[]>(previous?.ack_flags || []),
    [airConfirmed, setAirConfirmed] = useState(!!previous?.air_confirmed),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('')
  const initialSea = String(previous?.adjusted_plan ?? '')
  const initialAir = String(previous?.adjusted_air ?? '')
  const [sea, setSea] = useState(initialSea)
  const [air, setAir] = useState(initialAir)
  const changed = sea !== initialSea || air !== initialAir
  const hasAdjustment = sea !== '' || air !== ''
  const pair = JSON.stringify([trialPath, sea, air])
  const [trial, setTrial] = useState<{
    key: string
    message: string
    total?: string
    impact?: NonNullable<RowDetails['quantity_context']>['trial']
  }>()
  const payload = { adjusted_plan: sea || null, adjusted_air: air || null }
  useEffect(() => {
    if (!trialPath || !hasAdjustment || !changed) return
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      try {
        const result = await api(trialPath, { adjusted_plan: sea || null, adjusted_air: air || null }, 'POST', undefined, controller.signal)
        if (!controller.signal.aborted) {
          window.dispatchEvent(new Event('review-trial'))
          setTrial({ key: pair, message: result.advice || '', total: result.order_total, impact: result.impact })
        }
      } catch (err: any) {
        if (!controller.signal.aborted) setTrial({ key: pair, message: err.message })
      }
    }, 180)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [trialPath, changed, hasAdjustment, sea, air, pair])
  const preview = !changed
    ? { message: previous?.adjusted_advice, total: previous?.order_total, impact: row?.quantity_context?.trial }
    : trial?.key === pair ? trial : undefined
  const declaredSea = String(row?.input.sea_plan_qty ?? 0)
  const declaredAir = String(row?.input.air_plan_qty ?? 0)
  const total = hasAdjustment ? preview?.total : previous?.declared_total
  const unit = row?.quantity_context?.unit || 'pcs'
  const dirty =
    changed ||
    decision !== initialDecision ||
    reasonCode !== (previous?.reason_code || '') ||
    reason !== (previous?.reason || '') ||
    airConfirmed !== !!previous?.air_confirmed ||
    acks.length !== (previous?.ack_flags?.length || 0) ||
    acks.some((f) => !previous?.ack_flags?.includes(f))
  useEffect(() => {
    onDirty?.(dirty)
    return () => onDirty?.(false)
  }, [dirty, onDirty])
  const rejected = decision === 'REJECTED'
  const needsProof = !rejected && verifyAir && (!airConfirmed || !reason.trim())
  const cannotSave = !decision || (!rejected && blocked) || needsProof
  const mismatch = !!row && !!trialPath && (
    (sea !== '' && Number(sea) !== Number(declaredSea)) ||
    (air !== '' && Number(air) !== Number(declaredAir))
  )
  const releaseHint = mismatch && !rejected ? tr(' · 按申报量', ' · As filed') : ''
  const saving = useRef(false)
  const [savingNext, setSavingNext] = useState(false)
  async function confirm(e: FormEvent) {
    e.preventDefault()
    if (saving.current || cannotSave) return
    saving.current = true
    const next = ((e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement)?.value === 'next'
    setSavingNext(next)
    setBusy(true)
    setError('')
    try {
      await onConfirm(
        {
          ...(trialPath && changed ? payload : {}),
          decision,
          reason: reason.trim(),
          reason_code: !rejected && exceptionCount ? reasonCode : '',
          ack_flags: rejected ? [] : acks,
          air_confirmed: !rejected && airConfirmed,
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
      {!blocked && !verifyAir && flags.length > 0 && <p className="muted">{flags.map((f) => flagLabels[f] || f).join(' · ')}</p>}
      {blocked && !rejected && <p className="confirmation-filter">{airHold
        ? tr('选中行含需单独处理的空运，暂不能批量批准。', 'Review flagged air shipments separately before bulk approval.')
        : tr('本行不能批准。请选“不批准”，由计划员修改后重提。', 'Select Reject and ask the planner to revise the line.')}</p>}
      {trialPath && (
        <details className="adjustment transport-adjustment" open={initialSea || initialAir ? true : undefined}>
          <summary>{tr('复审建议数量', 'Reviewer suggestions')}</summary>
          <div className="transport-pair">
            <label>
              {tr('建议海运量', 'Suggested sea quantity')}
              <input aria-label={tr('建议海运量', 'Suggested sea quantity')} type="number" min="0" step="any"
                value={sea} placeholder={declaredSea} onChange={(e) => setSea(e.target.value)} />
            </label>
            <label>
              {tr('建议空运量', 'Suggested air quantity')}
              <input aria-label={tr('建议空运量', 'Suggested air quantity')} type="number" min="0" step="any"
                value={air} placeholder={declaredAir} onChange={(e) => setAir(e.target.value)} />
            </label>
          </div>
          <div className="transport-total" aria-live="polite">
            <span>{tr('建议合计', 'Suggested total')}</span>
            <strong>{total ?? (hasAdjustment && !preview ? '…' : '—')} {unit}</strong>
          </div>
          {hasAdjustment && preview?.message && <output aria-live="polite">{planMessage(preview.message)}</output>}
          <small>{tr('退回后由计划员决定是否采纳。批准时按本版提交量放行。', 'The planner can adopt suggestions after return. Approval releases the submitted quantities.')}</small>
        </details>
      )}
      {mismatch && row && (
        <TrialComparison row={row} sea={sea || declaredSea} air={air || declaredAir} rejected={rejected} impact={preview?.impact} />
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
                disabled={blocked && value === 'APPROVED'}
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
      {!rejected && !blocked && exceptionCount > 0 && (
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
                  mismatch && [sea, air].every((v) => Number(v) >= 0 && Number.isFinite(Number(v)))
                    ? tr(
                        '请核对海运 ' + (sea || declaredSea) + '、空运 ' + (air || declaredAir) + ' ' + u + '，确认后修改申报。',
                        'Please check sea ' + (sea || declaredSea) + ' and air ' + (air || declaredAir) + ' ' + u + ' and revise if confirmed.',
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
        !blocked && <details open={previous?.status || verifyAir ? true : undefined}>
          <summary>{verifyAir ? tr('缺少运输资料，请核实空运并填写依据','Verify air eligibility and enter evidence') : systemText('补充复审记录（选填）')}</summary>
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
          {(verifyAir || flags.includes('AIR')) && (
            <label className="check-row">
              <input type="checkbox" checked={airConfirmed} onChange={(e) => setAirConfirmed(e.target.checked)} />
              <span>{verifyAir ? tr('已核实允许空运','Air transport verified') : systemText('已单独确认空运必要性')}</span>
            </label>
          )}
          <label>
            {verifyAir ? tr('复审备注（必填）', 'Review note (required)') : systemText('复审备注')}
            <textarea
              required={verifyAir}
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
          disabled={busy || cannotSave}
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
            disabled={busy || cannotSave}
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
