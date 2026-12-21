import { ArchiveRestore, RefreshCw, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { Notify } from '../ActionFeedback'
import { api, date, planStateLabel } from '../api'
import { tr, warehouseName } from '../i18n'
import { Badge, Empty, Modal, Notice } from '../ui'
import PageNavigator from '../PageNavigator'
import SearchField from '../SearchField'
import { planPage, planSearch } from './planSearch'
import { usePlanVisibility } from '../plan/usePlanVisibility'
import type { BatchSummary } from './types'
import { RenameButton, RenamePlan } from './RenamePlan'
import { ChangeCountry, CountryButton } from './ChangeCountry'
import './plan-bin.css'

type Header = Pick<BatchSummary, 'id' | 'title' | 'number' | 'period' | 'warehouse' | 'warehouse_name' | 'owner_name' | 'state'>
type Active = Header & Pick<BatchSummary, 'current_id' | 'revision' | 'updated_at'>
type Deleted = Header & { entry_id: string; deleted_by: string; deleted_at: string }
type Bin = { token: string; shared: boolean; items: Deleted[] }
type Props = { admin: boolean; notify: Notify; refresh: () => void; close: () => void }
type Action = { kind: 'move'; plan: Active } | { kind: 'empty'; snapshot: Bin }

function PlanIdentity({ plan }: { plan: Header }) {
  return (
    <div className="bin-identity">
      <div>
        <strong>{plan.title}</strong>
        <Badge value={plan.state} label={planStateLabel(plan.state)} />
      </div>
      <small>{[plan.number, warehouseName(plan.warehouse_name), plan.period, plan.owner_name].join(' · ')}</small>
    </div>
  )
}

export function DeletePlanButton({ plan, onClick }: { plan: Active; onClick: () => void }) {
  const label = tr('删除计划', 'Delete plan')
  return (
    <button type="button" className="icon-button plan-remove" title={label}
      aria-label={label + ' · ' + plan.title + ' · ' + plan.number} onClick={onClick}>
      <Trash2 size={16} />
    </button>
  )
}

export function PlanConfirmation({ action, admin, notify, refresh, close }: Props & { action: Action }) {
  const [busy, setBusy] = useState(false)
  const [stale, setStale] = useState(false)
  const [error, setError] = useState('')
  const sending = useRef(false)
  const name = admin ? tr('管理员共享回收站', 'Shared admin recycle bin') : tr('我的回收站', 'My recycle bin')
  const count = action.kind === 'empty' ? action.snapshot.items.length : 0
  async function submit() {
    if (sending.current || stale) return
    sending.current = true
    setBusy(true)
    setError('')
    try {
      if (action.kind === 'move') {
        const { id, current_id, revision } = action.plan
        await api('/batches/' + id + '/trash', { confirmed: true, current_id, revision, expected_title: action.plan.title })
        notify(tr('计划已移入回收站', 'Plan moved to the recycle bin'), 'success')
      } else {
        await api('/plan-bin/empty', { token: action.snapshot.token, count, confirmed: true })
        notify(tr('已永久删除 ' + count + ' 份计划', 'Permanently deleted ' + count + ' plans'), 'success')
      }
      refresh()
      close()
    } catch (e: any) {
      setError(e.message)
      if ([404, 409].includes(e.status)) {
        setStale(true)
        refresh()
      }
    } finally {
      setBusy(false)
      sending.current = false
    }
  }
  return (
    <Modal title={action.kind === 'move' ? tr('删除这份计划？', 'Delete this plan?') : tr('清空回收站？', 'Empty recycle bin?')}
      closeDisabled={busy} onClose={close}>
      <div className="modal-body bin-confirm">
        {action.kind === 'move' ? (
          <>
            <PlanIdentity plan={action.plan} />
            <p>{tr('删除后，所有人的计划列表都会移除这份计划。', 'This plan will disappear from everyone’s plan list.')}</p>
            <p>{admin
              ? tr('任一管理员都能从「' + name + '」恢复原状态和记录。', 'Any administrator can restore its status and history from the ' + name + '.')
              : tr('只有你能从「' + name + '」恢复原状态和记录。', 'Only you can restore its status and history from ' + name + '.')}</p>
            {['SUBMITTED', 'IN_REVIEW'].includes(action.plan.state) &&
              <Notice message={tr('删除后将暂停这份计划的复审和提醒。', 'Review and reminders will stop for this plan.')} />}
          </>
        ) : (
          <>
            <p>{tr('将永久删除「' + name + '」中的全部 ' + count + ' 份计划及其审核记录。', 'This permanently deletes all ' + count + ' plans and their review records from ' + name + '.')}</p>
            <Notice tone="error" message={admin
              ? tr('清空后，所有管理员都无法恢复。', 'No administrator can restore these plans afterwards.')
              : tr('清空后无法恢复。', 'This cannot be undone.')} />
          </>
        )}
        {error && <Notice tone="error" message={error} />}
        <div className="modal-actions">
          <button type="button" className="secondary" onClick={close} disabled={busy}>{tr('取消', 'Cancel')}</button>
          <button type="button" className="primary bin-danger" disabled={busy || stale} onClick={submit}>
            {busy ? tr('处理中…', 'Working…') : action.kind === 'move' ? tr('确认删除', 'Confirm deletion')
              : tr('永久删除 ' + count + ' 份', 'Delete ' + count + ' forever')}
          </button>
        </div>
      </div>
    </Modal>
  )
}

export function PlanBin({ admin, notify, refresh, close, manageFirst }: Props & { manageFirst: boolean }) {
  const [manage, setManage] = useState(admin && manageFirst)
  const [renaming, setRenaming] = useState<Active | null>(null)
  const [moving, setMoving] = useState<Active | null>(null)
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [bin, setBin] = useState<Bin | null>(null)
  const [index, setIndex] = useState<Active[]>([])
  const [action, setAction] = useState<Action | null>(null)
  const [reload, setReload] = useState(0)
  const [loading, setLoading] = useState(true)
  const [restoring, setRestoring] = useState('')
  const [error, setError] = useState('')
  const [receipt, setReceipt] = useState('')
  useEffect(() => {
    const request = new AbortController()
    const { signal } = request
    setLoading(true)
    setError('')
    async function read() {
      if (manage) {
        const response = await api<Active[]>('/plan-management', undefined, 'GET', undefined, signal)
        if (!signal.aborted) setIndex(response)
      } else {
        const response = await api<Bin>('/plan-bin', undefined, 'GET', undefined, signal)
        if (!signal.aborted) setBin(response)
      }
    }
    read().catch((e) => {
      if (!signal.aborted) setError(e.message)
    }).finally(() => {
      if (!signal.aborted) setLoading(false)
    })
    return () => request.abort()
  }, [manage, reload])
  function update() {
    setReload((n) => n + 1)
    refresh()
  }
  function changeTab(next: boolean) {
    setManage(next)
    setSearch('')
    setReceipt('')
    setPage(1)
  }
  async function restore(plan: Deleted) {
    setRestoring(plan.id)
    setReceipt('')
    setError('')
    try {
      await api('/plan-bin/' + plan.id + '/restore', { entry_id: plan.entry_id })
      setReceipt(tr('已恢复 ', 'Restored ') + plan.title + ' · ' + plan.number)
      update()
    } catch (e: any) {
      setError(e.message)
    } finally {
      setRestoring('')
    }
  }
  const find = planSearch(search)
  const source: (Deleted | Active)[] = manage ? index : (bin?.items || [])
  const filtered = source.filter((b) => find([b.title, b.number, b.warehouse, b.warehouse_name,
    warehouseName(b.warehouse_name), b.period, b.owner_name, planStateLabel(b.state), 'deleted_by' in b ? b.deleted_by : '']))
  const result = planPage(filtered, page, 8)
  usePlanVisibility(manage ? result.rows.map(plan => plan.id) : [], missing => {
    setIndex(rows => rows.filter(plan => !missing.has(plan.id)))
    if (renaming && missing.has(renaming.id)) setRenaming(null)
    if (moving && missing.has(moving.id)) setMoving(null)
    if (action?.kind === 'move' && missing.has(action.plan.id)) setAction(null)
    update()
  }, { management: true, labels: result.rows })
  const disabled = !!restoring || loading
  return (
    <Modal wide title={manage ? tr('管理全部计划', 'Manage all plans') : admin ? tr('管理员共享回收站', 'Shared admin recycle bin') : tr('我的回收站', 'My recycle bin')}
      closeDisabled={!!restoring} onClose={close}>
      <div className="modal-body plan-bin">
        {admin && (
          <div className="bin-switch">
            <button aria-pressed={!manage} disabled={!!restoring} onClick={() => changeTab(false)}>{tr('回收站', 'Recycle bin')}</button>
            <button aria-pressed={manage} disabled={!!restoring} onClick={() => changeTab(true)}>{tr('管理全部计划', 'Manage all plans')}</button>
          </div>
        )}
        <div className="bin-controls">
          <SearchField label={tr('搜索计划、编号、仓库或姓名', 'Plan, code, warehouse or name')} value={search}
            onChange={(value) => { setSearch(value); setPage(1) }} />
          <button className="icon-button" aria-label={tr('刷新列表', 'Refresh list')} disabled={disabled} onClick={() => setReload((n) => n + 1)}>
            <RefreshCw size={16} />
          </button>
          {!manage && bin && bin.items.length > 0 && !search.trim() && (
            <button className="text-button bin-empty" disabled={disabled || !!error}
              onClick={() => setAction({ kind: 'empty', snapshot: bin })}>
              <Trash2 size={15} />{tr('清空回收站', 'Empty bin')}
            </button>
          )}
        </div>
        {receipt && <Notice tone="success" message={receipt} raw />}
        {error ? <Notice tone="error" message={error} /> : loading ?
          <div className="bin-loading" role="status">{tr('正在读取计划…', 'Loading plans…')}</div> :
          result.rows.length ? (
            <>
              <ul className="bin-rows" key={result.page}>
                {result.rows.map((plan) => (
                  <li key={plan.id}>
                    <div>
                      <PlanIdentity plan={plan} />
                      <small>{'entry_id' in plan
                        ? tr(plan.deleted_by + ' 删除于 ', 'Deleted by ' + plan.deleted_by + ' · ') + date(plan.deleted_at)
                        : tr('更新于 ', 'Updated ') + date(plan.updated_at)}</small>
                    </div>
                    {'entry_id' in plan ? (
                      <button className="text-button" disabled={disabled} onClick={() => restore(plan)}
                        aria-label={tr('恢复', 'Restore') + ' · ' + plan.number}>
                        <ArchiveRestore size={16} />{restoring === plan.id ? tr('恢复中…', 'Restoring…') : tr('恢复', 'Restore')}
                      </button>
                    ) : <div className="bin-plan-actions">
                      <CountryButton plan={plan} open={() => setMoving(plan)} />
                      <RenameButton plan={plan} open={() => setRenaming(plan)} />
                      <DeletePlanButton plan={plan} onClick={() => setAction({ kind: 'move', plan })} />
                    </div>}
                  </li>
                ))}
              </ul>
              <div className="plan-list-pages">
                <span>{tr('共 ' + filtered.length + ' 份计划', filtered.length + ' plans')}</span>
                {result.pages > 1 && <PageNavigator page={result.page} pages={result.pages} disabled={disabled} onPage={setPage} />}
              </div>
            </>
          ) : <Empty title={search.trim() ? tr('没有匹配的计划', 'No matching plans') :
            manage ? tr('暂无计划', 'No plans') : tr('回收站为空', 'Recycle bin is empty')} />}
      </div>
      {moving && <ChangeCountry plan={moving} notify={notify} close={() => setMoving(null)} refresh={update}
        saved={() => { setReceipt(tr('国家已更正', 'Country changed') + ' · ' + moving.number); update() }} />}
      {renaming && <RenamePlan plan={renaming} notify={notify} close={() => setRenaming(null)} refresh={update}
        saved={(title) => { setReceipt(tr('名称已更新', 'Renamed') + ' · ' + title + ' · ' + renaming.number); update() }} />}
      {action && <PlanConfirmation action={action} admin={admin} notify={notify} close={() => setAction(null)} refresh={() => { setReceipt(''); update() }} />}
    </Modal>
  )
}
