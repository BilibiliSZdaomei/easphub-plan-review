import { useState } from 'react'
import { Copy, Check } from 'lucide-react'
import { tr } from '../i18n'
import type { ReviewTotals } from './workflow'
import './handoff-brief.css'
export type Scope = { id: string; number: string; title: string; seq: number; warehouse: string }
export default function HandoffBrief({
  plan,
  recipient,
  counts,
  last,
}: {
  plan: Scope
  recipient?: string
  counts: ReviewTotals
  last?: string
}) {
  const [note, setNote] = useState('')
  const [copied, setCopied] = useState('')
  const [manual, setManual] = useState(false)
  const link = new URL(location.pathname, location.origin)
  link.searchParams.set('plan', plan.id)
  const text = [
    tr('复审交接', 'Review handoff') + (recipient ? ' → ' + recipient : ''),
    plan.title + ' · ' + plan.number + ' · V' + plan.seq + ' · ' + plan.warehouse,
    tr('已审 ', 'Reviewed ') +
      counts.reviewed +
      '/' +
      counts.total +
      ' · ' +
      tr('待审 ', 'Pending ') +
      Math.max(0, counts.total - counts.reviewed) +
      ' · ' +
      tr('不批准 ', 'Rejected ') +
      counts.rejected +
      ' · ' +
      tr('退回 ', 'Returned ') +
      counts.returned +
      ' · ' +
      tr('例外 ', 'Exceptions ') +
      counts.exception,
    last && tr('上次处理 ', 'Last part ') + last,
    note.trim(),
    link.href,
  ]
    .filter(Boolean)
    .join('\n')
  return (
    <details className="handoff-brief">
      <summary>{tr('准备交接摘要', 'Prepare handoff note')}</summary>
      <label>
        {tr('接手提示 · 仅用于复制', 'Note for recipient · Copy only')}
        <textarea maxLength={600} rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <textarea
        className="brief-output"
        aria-label={tr('交接摘要', 'Handoff summary')}
        rows={6}
        readOnly
        onFocus={(e) => e.target.select()}
        value={text}
      />
      <div>
        <small role="status">
          {manual
            ? tr('请选中上框手动复制', 'Select the text above to copy manually')
            : tr('复制不会发送消息，仍需确认转交', 'Copy only. Confirm transfer separately.')}
        </small>
        <button
          className="secondary compact"
          type="button"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(text)
              setCopied(text)
              setManual(false)
            } catch {
              setManual(true)
            }
          }}
        >
          {copied === text ? (
            <>
              <Check size={14} />
              {tr('已复制', 'Copied')}
            </>
          ) : (
            <>
              <Copy size={14} />
              {tr('复制摘要', 'Copy summary')}
            </>
          )}
        </button>
      </div>
    </details>
  )
}
