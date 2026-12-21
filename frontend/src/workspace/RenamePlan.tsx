import { Pencil } from 'lucide-react'
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import type { Notify } from '../ActionFeedback'
import { api } from '../api'
import { tr } from '../i18n'
import { Modal, Notice } from '../ui'
import type { BatchSummary } from './types'
import './rename-plan.css'

type NamedPlan = Pick<BatchSummary, 'id' | 'title' | 'number' | 'current_id' | 'warehouse'>

export function RenameButton({ plan, disabled, open }: { plan: NamedPlan; disabled?: boolean; open: () => void }) {
  const label = tr('修改计划名称', 'Rename plan')
  return (
    <button type="button" className="icon-button plan-rename" title={label}
      aria-label={label + ' · ' + plan.title + ' · ' + plan.number} disabled={disabled} onClick={open}>
      <Pencil size={15} aria-hidden="true" />
    </button>
  )
}

export function RenamePlan({ plan, notify, close, refresh, saved }: {
  plan: NamedPlan
  notify: Notify
  close: () => void
  refresh: () => void
  saved: (title: string) => void
}) {
  // A background refresh must not replace the identity the user started editing.
  const [original] = useState(plan)
  const [name, setName] = useState(original.title)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [stale, setStale] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const sending = useRef(false)
  const operation = useRef<{ title: string; key: string } | null>(null)
  const hint = useId()
  const title = name.trim()
  const length = Array.from(title).length
  const valid = length > 0 && length <= 120 && title !== original.title
  useEffect(() => {
    input.current?.focus()
    input.current?.select()
  }, [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!valid || sending.current || stale) return
    sending.current = true
    setBusy(true)
    setError('')
    try {
      if (operation.current?.title !== title) operation.current = { title, key: crypto.randomUUID() }
      const result = await api<{ title: string }>('/batches/' + original.id + '/rename', {
        current_id: original.current_id, expected_title: original.title, expected_warehouse: original.warehouse, title,
      }, 'POST', operation.current.key)
      saved(result.title)
      close()
      notify(tr('计划名称已更新', 'Plan renamed'), 'success')
    } catch (e: any) {
      setError(e.message)
      setStale([403, 404, 409].includes(e.status))
    } finally {
      sending.current = false
      setBusy(false)
    }
  }

  return (
    <Modal title={tr('修改计划名称', 'Rename plan')} onClose={close} closeDisabled={busy}>
      <form className="modal-body rename-plan-form" onSubmit={submit}>
        <div className="rename-plan-original">
          <small>{tr('原名称', 'Current name')} · {original.number}</small>
          <strong>{original.title}</strong>
        </div>
        <label>
          <span>{tr('新名称', 'New name')}<small aria-live="polite" className={length > 120 ? 'over-limit' : ''}>{length} / 120</small></span>
          <input ref={input} value={name} disabled={busy || stale} required autoComplete="off"
            aria-label={tr('新名称', 'New name')} aria-describedby={hint}
            aria-invalid={!length || length > 120} onChange={(e) => { setName(e.target.value); setError('') }} />
        </label>
        <small id={hint}>{!length ? tr('名称不能为空。', 'Enter a name.') : length > 120
          ? tr('名称不能超过 120 个字符。', 'Use at most 120 characters.')
          : tr('可直接编辑完整名称，所有版本共用。计划编号、明细和审核结果保持不变。',
            'Edit the full name for all versions. The plan number, lines and review results stay the same.')}</small>
        {error && <Notice message={error} tone="error" />}
        <div className="modal-actions">
          <button type="button" className="secondary" disabled={busy} onClick={close}>{tr('取消', 'Cancel')}</button>
          {stale ? <button type="button" className="primary" onClick={() => { close(); refresh() }}>
            {tr('刷新计划', 'Refresh plan')}
          </button> : <button type="submit" className="primary" disabled={!valid || busy}>
            {busy ? tr('保存中…', 'Saving…') : tr('保存名称', 'Save name')}
          </button>}
        </div>
      </form>
    </Modal>
  )
}
