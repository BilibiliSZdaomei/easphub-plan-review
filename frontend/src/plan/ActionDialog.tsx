import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { AirAttention, type AirItem } from './AirAttention'
import { PlanOverlap } from '../PlanOverlap'
import { type Report } from '../ConfirmationDialog'
import { systemText, tr } from '../i18n'
import { FreightLine, QuantityChecks } from '../QuantityImpact'
import ReviewForm, { ReasonOptions } from '../ReviewForm'
import ReviewPendingLabel from '../ReviewPendingLabel'
import { Busy, Modal, Notice, useFormExit } from '../ui'
export default function ActionDialog({
  ver,
  kind,
  count,
  splitCount,
  reviewMeta,
  onItem,
  onSubset,
  onClose,
  onConfirm,
}: {
  ver: { id: string; revision: number }
  splitCount: number
  kind: string
  reviewMeta: any
  onItem: (id: string, ids: string[]) => Promise<void>
  onSubset: (ids: string[]) => void
  count: number
  onClose: () => void
  onConfirm: (v: any) => Promise<void>
}) {
  const [text, setText] = useState(''),
    [code, setCode] = useState(''),
    [airReason, setAirReason] = useState(''),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false)
  const [reviewDirty, setReviewDirty] = useState(false)
  const saving = useRef(false)
  const close = useFormExit(!!(text || code || airReason || reviewDirty), busy, onClose)
  const changes = Object.fromEntries(
    Object.entries({ reason: text.trim(), reason_code: code, air_reason: airReason.trim() }).filter(
      ([, value]) => value !== '',
    ),
  )
  const [split, setSplit] = useState<Report | null>(null)
  const [retry, setRetry] = useState(0)
  const isSplit = kind === 'return' && splitCount > 0
  useEffect(() => {
    if (!isSplit) return
    const controller = new AbortController()
    setSplit(null)
    setError('')
    api<Report>(
      '/versions/' + ver.id + '/confirmation?stage=finalize',
      undefined,
      'GET',
      undefined,
      controller.signal,
    )
      .then((r) => {
        if (controller.signal.aborted) return
        if (
          r.revision !== ver.revision ||
          r.approved_quantities?.rows !== splitCount ||
          r.returned_quantities?.rows !== count
        )
          throw new Error(tr('版本已更新，请刷新。', 'Version changed. Refresh the plan.'))
        setSplit(r)
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message)
      })
    return () => controller.abort()
  }, [ver.id, ver.revision, isSplit, splitCount, count, retry])
  const air: AirItem[] = kind === 'review' ? reviewMeta.air_attention ?? [] : split?.approved_air_attention ?? []
  const otherCount = kind === 'review' ? reviewMeta.count - air.length : 0
  function leaveSelection() {
    return !(text || reviewDirty) || window.confirm(tr('放弃未保存的复审内容？', 'Discard unsaved review changes?'))
  }
  async function resolveAir(id: string, ids: string[]) {
    if (busy || !leaveSelection()) return
    setBusy(true)
    try { await onItem(id, ids) } catch (e: any) { setError(e.message) } finally { setBusy(false) }
  }
  const canSave =
    (!isSplit || (split?.revision === ver.revision && !air.length)) && (kind !== 'reason' || Object.keys(changes).length > 0)
  const names: Record<string, string> = {
    return: splitCount ? tr('放行并退回', 'Release and return') : systemText('退回计划'),
    review: kind === 'review' && reviewMeta.preserved > 0
      ? tr('本次复审 ' + reviewMeta.count + ' 行', 'Review ' + reviewMeta.count + ' pending lines')
      : tr(`复审所选 ${count} 行`, `Review ${count} selected rows`),
    resetReview: tr(
      `将 ${reviewMeta.reviewed} 行恢复为待审？`,
      reviewMeta.reviewed === 1 ? 'Reopen this row for review?' : `Reopen ${reviewMeta.reviewed} rows for review?`,
    ),
    reason: systemText('批量填写说明'),
    delete: systemText('移除所选计划行'),
    void: systemText('作废计划'),
  }
  return (
    <Modal title={names[kind]} closeDisabled={busy} onClose={close}>
      <div className="modal-body" inert={busy || undefined}>
        {error && <Notice message={error} tone="error" />}
        {kind === 'review' ? (
          <>
            <div className="qa-impact">
              <FreightLine title={tr('所选待审', 'Selected pending')} data={reviewMeta.quantities} />
              {!air.length && <p>
                {tr('批准时', 'On approval')} · {tr('普通批准', 'Regular')}{' '}
                {reviewMeta.count - reviewMeta.exception_count} · {tr('例外批准', 'Exception')}{' '}
                {reviewMeta.exception_count}
              </p>}
              <AirAttention items={air} busy={busy} onOpen={resolveAir} />
              {air.length > 0 && otherCount > 0 && (
                <button type="button" className="secondary compact" disabled={busy}
                  onClick={() => {
                    if (!leaveSelection()) return
                    const omitted = new Set(air.map(item => item.id))
                    onSubset(reviewMeta.ids.filter((id: string) => !omitted.has(id)))
                  }}>
                  {tr('先审其余 ' + otherCount + ' 行', 'Review the other ' + otherCount + ' lines')}
                </button>
              )}
              <QuantityChecks data={reviewMeta.checks} />
              <PlanOverlap rows={reviewMeta.overlaps} />
            </div>
            <p className="muted">
              {systemText('待复审')} {reviewMeta.count} {systemText('行')}
              {reviewMeta.preserved > 0 &&
                tr(
                  ` · 已有决定 ${reviewMeta.preserved} 行`,
                  ` · ${reviewMeta.preserved} decisions already recorded`,
                )}
              {reviewMeta.preserved_rejected > 0 &&
                tr(
                  ` · 其中不批准 ${reviewMeta.preserved_rejected} 行`,
                  ` · ${reviewMeta.preserved_rejected} rejected`,
                )}
            </p>
            {(reviewMeta.errors > 0 || reviewMeta.delayed > 0) && (
              <Notice
                message={[
                  reviewMeta.errors > 0 && systemText('数据错误 ') + reviewMeta.errors + systemText(' 行'),
                  reviewMeta.delayed > 0 &&
                    systemText('建议延迟补货 ') + reviewMeta.delayed + systemText(' 行'),
                ]
                  .filter(Boolean)
                  .join(' · ')}
              />
            )}
            <ReviewForm
              airHold={air.length > 0}
              flags={reviewMeta.flags}
              exceptionCount={reviewMeta.exception_count}
              onDirty={setReviewDirty}
              onConfirm={async (v) => {
                setBusy(true)
                try {
                  await onConfirm(v)
                } finally {
                  setBusy(false)
                }
              }}
            />
          </>
        ) : (
          <form
            onSubmit={async (e) => {
              e.preventDefault()
              if (!canSave || saving.current) return
              saving.current = true
              setBusy(true)
              setError('')
              try {
                await onConfirm(kind === 'reason' ? changes : { reason: text.trim() })
              } catch (e: any) {
                setError(e.message)
              } finally {
                saving.current = false
                setBusy(false)
              }
            }}
          >
            {kind === 'resetReview' && (
              <>
                <div className="qa-impact">
                  <p>
                    {reviewMeta.codes.join(tr('、', ', '))}
                    {reviewMeta.reviewed > reviewMeta.codes.length && tr(' 等', ' …')}
                  </p>
                  <strong>
                    {tr('批准', 'Approved')} {reviewMeta.approved}
                    {' · '}
                    {tr('例外批准', 'Exception approved')} {reviewMeta.exception}
                    {' · '}
                    {tr('不批准', 'Rejected')} {reviewMeta.rejected + reviewMeta.returned}
                  </strong>
                  {reviewMeta.pending > 0 && (
                    <p>
                      {tr(
                        `另有 ${reviewMeta.pending} 行已是待审，保持不变。`,
                        reviewMeta.pending === 1
                          ? 'One pending row will stay unchanged.'
                          : `${reviewMeta.pending} pending rows will stay unchanged.`,
                      )}
                    </p>
                  )}
                </div>
                <p>
                  {tr(
                    '原决定和备注保留在操作记录中。可用「撤销」恢复。',
                    'Previous decisions and notes remain in the activity log. Undo restores them.',
                  )}
                </p>
              </>
            )}
            {kind === 'return' && (
              <p>
                {splitCount
                  ? tr(
                      `已批准的 ${splitCount} 行将放行备料。只有不批准的 ${count} 行进入下一版，修改后再审。`,
                      `Release ${splitCount} approved lines for ordering. Only the ${count} rejected lines go into the next draft.`,
                    )
                  : tr(
                      '本版退回修改，本次不放行备料。',
                      'Return this version for changes. No lines will be released by this action.',
                    )}
              </p>
            )}
            {isSplit &&
              (!split ? (
                error ? (
                  <button type="button" className="text-button" onClick={() => setRetry((n) => n + 1)}>
                    {tr('重试', 'Retry')}
                  </button>
                ) : (
                  <Busy />
                )
              ) : (
                <div className="qa-impact">
                  {split.approved_quantities && (
                    <FreightLine title={tr('本版放行', 'Release')} data={split.approved_quantities} />
                  )}
                  {split.returned_quantities && (
                    <FreightLine title={tr('退回修改', 'Return')} data={split.returned_quantities} />
                  )}
                  <AirAttention items={air} busy={busy} onOpen={resolveAir} />
                  <QuantityChecks data={split.approved_checks} />
                  <PlanOverlap rows={split.approved_overlaps} />
                </div>
              ))}
            {kind === 'void' && <p>{systemText('确认作废这份计划？作废后无法继续提交。')}</p>}
            {kind === 'delete' && (
              <p>
                {systemText('将从当前草稿移除')} {count} {systemText('行物料。')}
              </p>
            )}
            {kind === 'reason' && (
              <>
                <p>
                  {systemText('更新所选')} {count} {systemText('行，留空的字段保留原值。')}
                </p>
                <label>
                  {systemText('原因类别')}
                  <select value={code} onChange={(e) => setCode(e.target.value)}>
                    <option value="">{systemText('选填')}</option>
                    <ReasonOptions />
                  </select>
                </label>
              </>
            )}
            {['return', 'void', 'reason'].includes(kind) && (
              <label>
                {kind === 'return'
                  ? systemText('整份计划备注（选填）')
                  : kind === 'void'
                    ? systemText('作废原因（选填）')
                    : systemText('计划说明（选填）')}
                <textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} />
              </label>
            )}
            {kind === 'reason' && (
              <label>
                {systemText('空运说明（仅在需要统一补充时填写）')}
                <textarea rows={2} value={airReason} onChange={(e) => setAirReason(e.target.value)} />
              </label>
            )}
            <div className="modal-actions">
              <button type="button" className="secondary" disabled={busy} onClick={close}>
                {systemText('返回')}
              </button>
              <button className="primary" aria-busy={busy || undefined} disabled={busy || !canSave}>
                <ReviewPendingLabel busy={busy} waiting={systemText('正在处理…')}>
                  {kind === 'return' && splitCount
                    ? tr('确认放行并退回', 'Confirm release and return')
                    : kind === 'resetReview'
                      ? tr('恢复为待审', 'Mark as pending')
                      : systemText('确认')}
                </ReviewPendingLabel>
              </button>
            </div>
          </form>
        )}
      </div>
    </Modal>
  )
}
