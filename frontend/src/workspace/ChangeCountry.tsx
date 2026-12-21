import { Globe2 } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import type { Notify } from '../ActionFeedback'
import { api } from '../api'
import { tr, warehouseName } from '../i18n'
import { Modal, Notice } from '../ui'
import type { BatchSummary } from './types'
import './change-country.css'

type Plan = Pick<BatchSummary, 'id' | 'number' | 'title' | 'current_id' | 'revision'>
type Place = { code: string; market: string; name: string }
type Choice = { id: string; name: string }
type Destination = Place & {
  transfer: boolean; owners: Choice[]; replace_snapshot: boolean; snapshots: (Choice & { as_of: string })[]
}
type Options = { title: string; owner: string; source: Place; destinations: Destination[] }
type Preview = {
  token: string; title: string; suggested_title: string; draft: boolean; source: Place; target: Place
  old_owner: string; owner: string; transfer: boolean; unclaim: boolean
  rows: number; reviewed: number; released: number; ordered: number; unverified: number
  rule: string; snapshot: string | null; pending: number; file_rows: number; reset_overrides: number
}

function place(w: Place) {
  return warehouseName(w.market) + ' · ' + warehouseName(w.name)
}

export function CountryButton({ plan, disabled, open }: { plan: Plan; disabled?: boolean; open: () => void }) {
  const title = tr('更改国家', 'Change country')
  return <button type="button" className="text-button change-country" onClick={open} disabled={disabled}
    aria-label={title + ' · ' + plan.title + ' · ' + plan.number}>
    <Globe2 size={15} aria-hidden="true" />{title}
  </button>
}

function Impact({ change: c }: { change: Preview }) {
  return <div className="country-impact" role="status">
    <strong>{warehouseName(c.source.market)} → {place(c.target)}</strong>
    {c.transfer && <div>{tr('负责人', 'Owner')}　{c.old_owner} → {c.owner}</div>}
    {c.draft ? <>
      <div>{tr('审核标准', 'Standard')}　{c.rule}</div>
      {c.snapshot && <div>{tr('快照', 'Snapshot')}　{c.snapshot}</div>}
      <div>{tr('按目标仓标准重算 ' + c.rows + ' 行，保留申报数量，清空草稿撤销和重做记录。',
        'Recalculate ' + c.rows + ' lines for this warehouse. Keep planned quantities and clear draft undo and redo history.')}</div>
      {c.pending > 0 && <strong className="country-warning">{tr(c.pending + ' 行需补齐计算依据。原仓库存不会带入。',
        c.pending + ' lines need reference data. Stock from the former warehouse will be removed.')}</strong>}
      {c.file_rows > 0 && <div>{tr('保留计划内填写或导入的资料。请核对库存和销量是否属于目标国家。',
        'The supplied data will stay with the plan. Check that stock and sales belong to this country.')}</div>}
      {c.reset_overrides > 0 && <strong>{tr(c.reset_overrides + ' 行基于原仓快照手动改过的参考数据会重置，请先核对。',
        'Manual changes to the old snapshot on ' + c.reset_overrides + ' lines will be reset.')}</strong>}
    </> : <>
      <div>{tr('本版共 ' + c.rows + ' 行，已逐行复审 ' + c.reviewed + ' 行。保留提交时的计算依据和审核结果。',
        'Reviewed ' + c.reviewed + ' of ' + c.rows + ' lines. The submitted basis and review results stay unchanged.')}</div>
      {c.unclaim && <div>{tr('原复审员无法在目标仓继续复审。计划将回到待领取，已保存的意见保留。',
        'The reviewer cannot continue at this warehouse. The plan will return to the queue with saved decisions.')}</div>}
    </>}
    {c.released > 0 && <div className="country-warning">
      {tr('整份计划已放行 ' + c.released + ' 行，其中 ' + c.ordered + ' 行已登记下单，' + c.unverified + ' 行待核实。统计转入新国家，原记录和外部订单不变。',
        c.released + ' released lines, ' + c.ordered + ' with orders, ' + c.unverified + ' unverified. Totals move to this country. Order records and external orders stay unchanged.')}
    </div>}
  </div>
}

export function ChangeCountry({ plan, notify, close, refresh, saved }: {
  plan: Plan; notify: Notify; close: () => void; refresh: () => void; saved: (canOpen: boolean) => void
}) {
  const [original] = useState(plan)
  const base = '/batches/' + original.id
  const [options, setOptions] = useState<Options>()
  const [code, setCode] = useState('')
  const [owner, setOwner] = useState('')
  const [snapshot, setSnapshot] = useState('')
  const [preview, setPreview] = useState<Preview>()
  const [rename, setRename] = useState(true)
  const [busy, setBusy] = useState(false)
  const [stale, setStale] = useState(false)
  const [error, setError] = useState('')
  const operation = useRef<{ key: string; payload: string } | null>(null)
  const sending = useRef(false)
  const target = options?.destinations.find(d => d.code === code)
  const valid = target && (!target.transfer || owner)
  const changedTitle = preview && preview.title !== preview.suggested_title

  function failed(e: any) {
    setError(e.message)
    setStale([403, 404, 409].includes(e.status))
  }
  useEffect(() => {
    const abort = new AbortController()
    const q = new URLSearchParams({ current_id: original.current_id, revision: String(original.revision) })
    api<Options>(base + '/countries?' + q, undefined, 'GET', undefined, abort.signal)
      .then(setOptions).catch(e => { if (!abort.signal.aborted) failed(e) })
    return () => abort.abort()
  }, [base, original])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!valid || sending.current || stale) return
    const input = { current_id: original.current_id, revision: original.revision,
      warehouse: code, owner_id: owner || null, snapshot_id: snapshot || null }
    sending.current = true
    setBusy(true)
    setError('')
    try {
      if (!preview) {
        setPreview(await api<Preview>(base + '/country-preview', input))
        setRename(true)
        return
      }
      const data = { ...input, token: preview.token, confirmed: true, update_title: !!changedTitle && rename }
      const payload = JSON.stringify(data)
      if (operation.current?.payload !== payload) operation.current = { payload, key: crypto.randomUUID() }
      const result = await api<{ can_open: boolean }>(base + '/country', data, 'POST', operation.current.key)
      close()
      saved(result.can_open)
      notify(tr('计划已更正至', 'Plan moved to ') + place(preview.target), 'success')
    } catch (e: any) {
      failed(e)
    } finally {
      sending.current = false
      setBusy(false)
    }
  }

  return <Modal title={tr('更改国家', 'Change country')} onClose={close} closeDisabled={busy}>
    <form className="modal-body country-form" onSubmit={submit}>
      <div className="country-origin">
        <small>{original.number}{options && ' · ' + options.owner}</small>
        <strong>{preview?.title ?? options?.title ?? original.title}</strong>
        {options && <span>{tr('当前国家', 'Current country')}　{place(options.source)}</span>}
      </div>
      {!options && !error && <small>{tr('正在读取可选国家…', 'Loading countries…')}</small>}
      {options && !preview && (options.destinations.length === 0 ?
        <p>{tr('你没有其他仓库的权限。如需更改国家，请联系管理员。',
          'You have no other warehouses. Contact an administrator to change the country.')}</p> : <>
        <label>{tr('目标国家与仓库', 'Destination country and warehouse')}
          <select required disabled={busy || stale} value={code} onChange={e => {
            setCode(e.target.value); setOwner(''); setSnapshot(''); setError('')
          }}>
            <option value="">{tr('请选择国家与仓库', 'Choose country and warehouse')}</option>
            {options.destinations.map(d => <option value={d.code} key={d.code}>{place(d)}</option>)}
          </select>
        </label>
        {target?.transfer && <label>{tr('新负责人', 'New owner')}
          <select required value={owner} disabled={busy || stale || !target.owners.length}
            onChange={e => { setOwner(e.target.value); setError('') }}>
            <option value="">{tr('请选择负责人', 'Select owner')}</option>
            {target.owners.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
          <small>{target.owners.length
            ? tr('原负责人没有目标仓权限，请同时移交计划。', 'The current owner lacks access. Select a new owner.')
            : tr('暂无符合条件的接手人，请先为计划员分配目标仓权限。', 'Give a planner access to this warehouse first.')}</small>
        </label>}
        {target?.replace_snapshot && <label>{tr('目标仓数据快照', 'Destination snapshot')}
          <select value={snapshot} disabled={busy || stale} onChange={e => { setSnapshot(e.target.value); setError('') }}>
            <option value="">{tr('暂不绑定，稍后补齐依据', 'Leave unbound and supply data later')}</option>
            {target.snapshots.map(s => <option key={s.id} value={s.id}>{s.name} · {s.as_of}</option>)}
          </select>
          <small>{tr('原仓专属快照不能带到其他国家。', 'Warehouse-specific stock cannot be carried over.')}</small>
        </label>}
        <small>{tr('更正适用于整份计划的所有版本，计划编号不变。', 'Applies to all versions. The plan number stays the same.')}</small>
      </>)}
      {preview && <>
        <Impact change={preview} />
        {changedTitle && <label className="country-title">
          <input type="checkbox" checked={rename} disabled={busy || stale} onChange={e => setRename(e.target.checked)} />
          <span>{tr('同步更新名称中的国家', 'Update country in the plan name')}<small>{preview.suggested_title}</small></span>
        </label>}
      </>}
      {error && <Notice message={error} tone="error" />}
      <div className="modal-actions">
        <button type="button" className="secondary" disabled={busy} onClick={() => {
          if (preview && !stale) { setPreview(undefined); setError('') } else close()
        }}>{preview && !stale ? tr('上一步', 'Back') : tr('取消', 'Cancel')}</button>
        {stale || (error && !options) ? <button type="button" className="primary" onClick={() => { close(); refresh() }}>
          {tr('刷新计划', 'Refresh plan')}
        </button> : !!options?.destinations.length && <button type="submit" className="primary" disabled={!valid || busy}>
          {busy ? tr('处理中…', 'Working…') : preview ? tr('确认更改', 'Confirm change') : tr('核对变更', 'Review change')}
        </button>}
      </div>
    </form>
  </Modal>
}
