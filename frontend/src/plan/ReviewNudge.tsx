import { BellRing, Check } from 'lucide-react'
import { useRef, useState } from 'react'
import type { Notify } from '../ActionFeedback'
import { api, date } from '../api'
import { tr } from '../i18n'
import { Modal, Notice } from '../ui'

type Receipt = { at: string; duplicate: boolean; smtp: boolean; queued: number; recipients: number }

export function ReviewNudge({
  version,
  revision,
  title,
  reviewer,
  status,
  notify,
  disabled,
}: {
  version: string
  revision: number
  title: string
  reviewer: string | null
  status: { at: string | null; smtp: boolean }
  notify: Notify
  disabled: boolean
}) {
  const [sent, setSent] = useState<{ version: string; at: string } | null>(null)
  const [confirm, setConfirm] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const sending = useRef(false)
  const at = sent?.version === version ? sent.at : status.at
  if (at)
    return (
      <span className="planner-nudged" role="status" title={date(at)}>
        <Check size={15} aria-hidden />
        {tr('本轮已催单', 'Reminder requested')}
      </span>
    )
  async function send() {
    if (sending.current || disabled || revision !== confirm) return
    sending.current = true
    setBusy(true)
    setError('')
    try {
      const receipt = await api<Receipt>('/versions/' + version + '/nudge', { revision })
      setSent({ version, at: receipt.at })
      setConfirm(null)
      if (receipt.duplicate) notify(tr('本轮已催单，无需重复发送', 'Already reminded for this submission.'))
      else if (!receipt.smtp)
        notify(tr('已提交站内提醒，邮件服务未启用', 'In-app reminder queued. Email is disabled.'))
      else {
        const waiting = receipt.recipients - receipt.queued
        const submitted = tr(
          '已提交站内提醒，' + receipt.queued + ' 封邮件排队中',
          'In-app reminder queued. Emails queued ' + receipt.queued,
        )
        if (waiting)
          notify(submitted + tr('，另有 ' + waiting + ' 人待补邮箱', ' · Missing addresses ' + waiting))
        else notify(submitted, 'success')
      }
    } catch (e: any) {
      setError(e.message)
    } finally {
      setBusy(false)
      sending.current = false
    }
  }
  return (
    <>
      <button
        type="button"
        className="secondary planner-nudge"
        disabled={disabled || busy}
        onClick={() => {
          setConfirm(revision)
          setError('')
        }}
      >
        <BellRing size={15} aria-hidden />
        {tr('催单', 'Remind')}
      </button>
      {confirm !== null && (
        <Modal
          title={tr('发送复审提醒', 'Send review reminder')}
          closeDisabled={busy}
          onClose={() => setConfirm(null)}
        >
          <div className="modal-body">
            {error && <Notice tone="error" message={error} />}
            <strong className="nudge-plan-name">{title}</strong>
            <p>
              {reviewer
                ? tr(
                    '提醒 ' + reviewer + ' 继续处理这份计划。',
                    'Remind ' + reviewer + ' to continue this review.',
                  )
                : tr(
                    '提醒本轮通知的复审员领取计划。若原收件人已无权限，将提醒本仓复审员。',
                    'Remind the original recipients to claim this plan, or the warehouse review team if none are eligible.',
                  )}
            </p>
            <p className="muted">
              {status.smtp
                ? tr(
                    '本轮只能催单一次。站内提醒和邮件会排队发送，复审进度变化后将取消过期邮件。',
                    'Once per submission. In-app and email reminders are queued. Outdated emails are cancelled if the review moves on.',
                  )
                : tr(
                    '邮件服务未启用，仅发送站内提醒。本轮只能催单一次。',
                    'Email is disabled. Send an in-app reminder only. Once per submission.',
                  )}
            </p>
            {revision !== confirm && (
              <Notice
                message={tr('复审进度已更新，请关闭后重新确认。', 'Progress changed. Close and check again.')}
              />
            )}
            <div className="modal-actions">
              <button type="button" className="secondary" disabled={busy} onClick={() => setConfirm(null)}>
                {tr('取消', 'Cancel')}
              </button>
              <button
                type="button"
                className="primary"
                disabled={disabled || busy || revision !== confirm}
                onClick={send}
              >
                {busy ? tr('发送中…', 'Sending…') : tr('确认催单', 'Send reminder')}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </>
  )
}
