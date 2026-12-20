import { Ban, Check, ClipboardCheck, CircleAlert } from 'lucide-react'
import type { RefObject } from 'react'
import { useEffect, useRef, useState } from 'react'
import { systemText, tr } from '../i18n'
import QuickRejectPopover from '../QuickRejectPopover'
import { repeatsQuickPress } from './quickGesture'
import type { RowReview, SaveReceipt } from './planClient'
type QuickDecision = 'APPROVED' | 'REJECTED'
type RejectDraft = { id: string; anchor: HTMLButtonElement; reason: string }
type RowFeedback = {
  id: string
  code: string
  decision: QuickDecision
  stage: 'saving' | 'saved' | 'error'
  message: string
  revision: number
}

type QuickRow = {
  id: string
  input: { material_code: string; air_plan_qty?: string | number | null }
  decision?: { status: string } | null
  table_values: { decision: string; air_allowed?: string | null }
}
type QuickContext = {
  reviewNotes: Map<string, string>
  ver: { revision: number; items: QuickRow[] } | null
  busy: boolean
  lock: RefObject<boolean>
  reviewing: boolean
  versionId: string
  queryIdentity: string
  dialog: string
  detailId?: string
  focused: boolean
  onQuickEnter: (id: string) => void
  onAirReview: (row: QuickRow, trigger: HTMLButtonElement) => void
  submit: (data: RowReview) => Promise<SaveReceipt>
  setError: (message: string) => void
}
export function useQuickReview({
  reviewNotes,
  ver,
  busy,
  lock,
  reviewing,
  versionId,
  queryIdentity,
  dialog,
  detailId,
  focused,
  onQuickEnter,
  onAirReview,
  submit,
  setError,
}: QuickContext) {
  const [rowFeedback, setRowFeedback] = useState<RowFeedback | null>(null)
  const [rejectDraft, setRejectDraft] = useState<RejectDraft | null>(null)
  const noteKey = (id: string) => versionId + '/' + id
  function rememberReason(id: string, text: string) {
    if (text) reviewNotes.set(noteKey(id), text)
    else reviewNotes.delete(noteKey(id))
  }
  const lastPress = useRef<Parameters<typeof repeatsQuickPress>[0]>(null)
  useEffect(() => {
    lastPress.current = null
  }, [versionId, reviewing])
  const keyboardReview = useRef<{ trigger: HTMLButtonElement; nextId?: string } | null>(null)
  const quickWrites = useRef(false)
  const quickQueue = useRef<{ row: QuickRow; decision: QuickDecision; reason: string }[]>([])
  const pendingQuick = useRef(new Map<string, QuickDecision>())
  const [pendingQuickRows, setPendingQuickRows] = useState(new Map<string, QuickDecision>())
  useEffect(() => setRejectDraft(null), [versionId, queryIdentity, reviewing, dialog, detailId, focused])
  useEffect(() => {
    // A batch action or a review in a different tab can also settle a row.
    if (reviewNotes.size) {
      for (const row of ver?.items ?? []) {
        if (row.decision) reviewNotes.delete(versionId + '/' + row.id)
      }
    }
    // A newer review or a filter refresh can remove the pending line while its editor is open.
    setRejectDraft((current) =>
      current && !ver?.items.some((row: QuickRow) => row.id === current.id && !row.decision) ? null : current,
    )
  }, [ver?.items, reviewNotes, versionId])
  useEffect(() => {
    const target = keyboardReview.current
    if (!target || busy || !rowFeedback || rowFeedback.stage === 'saving') return
    keyboardReview.current = null
    // A filtered row may disappear as soon as its decision is saved.
    if (
      !reviewing ||
      rowFeedback.stage !== 'saved' ||
      (document.activeElement !== document.body && document.activeElement !== target.trigger)
    )
      return
    const table = document.querySelector<HTMLTableElement>('.plan-table-panel table.plan-table')
    const buttons = Array.from(
      table?.querySelectorAll<HTMLButtonElement>('button[data-quick-decision]') || [],
    )
    const matchingButtons = buttons.filter((button) => button.dataset.quickDecision === rowFeedback.decision)
    const next =
      matchingButtons.find((button) => button.dataset.quickRow === target.nextId) || matchingButtons[0]
    const fallback =
      table?.querySelector<HTMLButtonElement>('.review-actions .row-detail-link:not(:disabled)') ||
      document.querySelector<HTMLButtonElement>('.review-categories button:not(:disabled)')
    const destination = next || fallback
    destination?.focus({ preventScroll: true })
  }, [busy, reviewing, rowFeedback])
  useEffect(
    () => () => {
      quickQueue.current.length = 0
    },
    [],
  )
  async function quickDecision(
    row: QuickRow,
    decision: QuickDecision,
    trigger: HTMLButtonElement,
    fromKeyboard: boolean,
    reason = '',
  ) {
    if (
      !ver ||
      ((lock.current || busy) && !quickWrites.current) ||
      row.decision ||
      pendingQuick.current.has(row.id)
    )
      return
    const nextIndex = ver.items.findIndex((item: QuickRow) => item.id === row.id) + 1
    keyboardReview.current = fromKeyboard
      ? { trigger, nextId: ver.items.slice(nextIndex).find((item: QuickRow) => !item.decision)?.id }
      : null
    pendingQuick.current.set(row.id, decision)
    setPendingQuickRows(new Map(pendingQuick.current))
    quickQueue.current.push({ row, decision, reason })
    if (decision === 'REJECTED') setRejectDraft(null)
    if (quickWrites.current) return
    quickWrites.current = true
    let revision = ver.revision
    try {
      while (quickQueue.current.length) {
        const next = quickQueue.current.shift()!
        const item = {
          id: next.row.id,
          code: next.row.input.material_code,
          decision: next.decision,
          revision,
        }
        try {
          const saved = await submit({
            revision,
            ids: [item.id],
            interaction: { mode: 'quick' },
            only_pending: true,
            decision: item.decision,
            reason: next.reason.trim(),
          })
          revision = saved.revision
          rememberReason(item.id, '')
          const outcome =
            item.decision === 'REJECTED'
              ? systemText('不批准')
              : saved.exception_count
                ? systemText('例外批准')
                : systemText('已批准')
          setRowFeedback({
            ...item,
            revision,
            stage: 'saved',
            message: saved.count ? outcome : systemText('该行已有复审决定'),
          })
        } catch (e: any) {
          const message = quickQueue.current.length
            ? e.message + tr('。后续点击尚未保存。', '. Subsequent decisions were not saved.')
            : e.message
          setRowFeedback({ ...item, stage: 'error', message })
          setError(message)
          quickQueue.current.length = 0
          break
        }
        pendingQuick.current.delete(item.id)
        setPendingQuickRows(new Map(pendingQuick.current))
      }
    } finally {
      quickWrites.current = false
      pendingQuick.current.clear()
      setPendingQuickRows(new Map())
    }
  }
  function requestQuickDecision(
    row: QuickRow,
    decision: QuickDecision,
    trigger: HTMLButtonElement,
    fromKeyboard: boolean,
  ) {
    if (
      !ver ||
      ((lock.current || busy) && !quickWrites.current) ||
      row.decision ||
      pendingQuick.current.has(row.id)
    )
      return
    if (decision === 'APPROVED') {
      setRejectDraft(null)
      void quickDecision(row, decision, trigger, fromKeyboard)
    } else if (rejectDraft && rejectDraft.id === row.id && rejectDraft.anchor === trigger) {
      void quickDecision(row, decision, trigger, fromKeyboard, rejectDraft.reason)
    } else {
      setRowFeedback((previous) => (previous?.stage === 'error' && previous.id !== row.id ? null : previous))
      setRejectDraft({ id: row.id, anchor: trigger, reason: reviewNotes.get(noteKey(row.id)) ?? '' })
    }
  }
  function quickActions(row: QuickRow) {
    if (!ver || !reviewing) return null
    const feedback = rowFeedback?.id === row.id ? rowFeedback : null
    if (row.decision) {
      if (feedback?.stage !== 'saved' || feedback.revision !== ver.revision) return null
      const status = row.decision.status
      const Icon = status === 'REJECTED' ? Ban : Check
      return (
        <span className="row-decision-receipt" data-status={status}>
          <Icon size={14} />
          {systemText(row.table_values.decision)}
        </span>
      )
    }
    const state = row.table_values.air_allowed
    const reviewAir = Number(row.input.air_plan_qty) > 0 && (state === '否' || state === '冲突' || state === '无数据')
    return (
      <span className="quick-row-actions">
        {(['APPROVED', 'REJECTED'] as const).map((decision) => {
          const approve = decision === 'APPROVED',
            followUp = approve && reviewAir,
            Icon = followUp ? (state === '无数据' ? ClipboardCheck : CircleAlert) : approve ? Check : Ban
          const label = followUp
            ? state === '无数据' ? tr('核实空运', 'Verify air shipment') : tr('查看空运限制', 'View air restriction')
            : approve ? systemText('批准') : tr('不批准', 'Reject')
          const saving = pendingQuickRows.get(row.id) === decision
          const expanded = !approve && rejectDraft?.id === row.id
          const hasDraft = !approve && !expanded && !!reviewNotes.get(noteKey(row.id))?.trim()
          return (
            <button
              key={decision}
              type="button"
              className={followUp ? 'quick-air' : approve ? 'quick-approve' : 'quick-reject'}
              data-reason-draft={hasDraft || undefined}
              data-usage-target={approve ? 'approve' : 'reject'}
              data-quick-decision={decision}
              data-quick-row={row.id}
              onPointerEnter={() => onQuickEnter(row.id)}
              onFocus={() => onQuickEnter(row.id)}
              aria-busy={saving || undefined}
              aria-haspopup={approve && !followUp ? undefined : 'dialog'}
              disabled={followUp && (busy || pendingQuickRows.size > 0)}
              aria-expanded={approve ? undefined : expanded}
              aria-controls={expanded ? 'reject-reason-' + row.id : undefined}
              data-unconfirmed={(feedback?.stage === 'error' && feedback.decision === decision) || undefined}
              title={
                expanded
                  ? tr('再次点击，确认不批准', 'Click again to confirm rejection')
                  : feedback?.stage === 'error' && feedback.decision === decision
                    ? feedback.message
                    : hasDraft
                      ? tr('继续填写不批准原因', 'Continue editing rejection reason')
                      : label
              }
              aria-label={label + ' ' + row.input.material_code}
              aria-description={hasDraft ? tr('有未提交的原因', 'Reason not submitted') : undefined}
              aria-disabled={pendingQuickRows.has(row.id) || (busy && !quickWrites.current) || undefined}
              onKeyDown={(event) => {
                if (event.repeat && ['Enter', ' '].includes(event.key)) event.preventDefault()
              }}
              onClick={(event) => {
                const { clientX, clientY, timeStamp, detail } = event
                const press = { clientX, clientY, timeStamp, detail }
                const repeated = repeatsQuickPress(lastPress.current, press)
                lastPress.current = press
                if (repeated) return
                if (followUp) {
                  if (!busy && !quickWrites.current) {
                    setRejectDraft(null)
                    setRowFeedback(null)
                    onAirReview(row, event.currentTarget)
                  }
                  return
                }
                requestQuickDecision(row, decision, event.currentTarget, detail === 0)
              }}
            >
              <Icon size={16} />
            </button>
          )
        })}
      </span>
    )
  }
  const rejectRow =
    reviewing && rejectDraft
      ? ver?.items.find((row: QuickRow) => row.id === rejectDraft.id && !row.decision)
      : null

  const rejectPopover = rejectDraft && rejectRow && (
    <QuickRejectPopover
      key={rejectDraft.id}
      id={'reject-reason-' + rejectDraft.id}
      anchor={rejectDraft.anchor}
      code={rejectRow.input.material_code}
      reason={rejectDraft.reason}
      busy={busy && !quickWrites.current}
      error={
        rowFeedback?.id === rejectRow.id &&
        rowFeedback.decision === 'REJECTED' &&
        rowFeedback.stage === 'error'
          ? rowFeedback.message
          : undefined
      }
      onReasonChange={(reason) => {
        rememberReason(rejectRow.id, reason)
        setRejectDraft((current) =>
          current?.anchor === rejectDraft.anchor ? { ...current, reason } : current,
        )
      }}
      onClose={(discard) => {
        lastPress.current = null
        if (discard) rememberReason(rejectRow.id, '')
        setRejectDraft((current) => (current?.anchor === rejectDraft.anchor ? null : current))
      }}
      onConfirm={() =>
        void quickDecision(
          rejectRow,
          'REJECTED',
          rejectDraft.anchor,
          !!document.activeElement?.matches(':focus-visible'),
          rejectDraft.reason,
        )
      }
    />
  )
  return {
    rowFeedback,
    clearFeedback: () => setRowFeedback(null),
    quickActions,
    rejectPopover,
    editingRejection: !!rejectDraft,
    pending: pendingQuickRows.size > 0,
  }
}
