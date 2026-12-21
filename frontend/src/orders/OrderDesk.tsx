import { ArrowLeft, ChevronRight, ClipboardList, RefreshCw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { usePlanVisibility } from '../plan/usePlanVisibility'
import { api, BASE, formatReviewTime } from '../api'
import { getLanguage, tr, warehouseName } from '../i18n'
import FileDownloadLink from '../FileDownloadLink'
import { Modal, Notice } from '../ui'
import type { BatchSummary } from '../workspace/types'
import { pending, type OrderSummary, type Report } from './orderTypes'
import OrderRows from './OrderRows'
import './order-desk.css'

type Props = {
  plans?: BatchSummary[]
  loadAll?:boolean
  batch: string
  version?: string
  close: () => void
  changed: () => void
}

export function OrderLink({ summary, open }: { summary: OrderSummary; open: () => void }) {
  const count = pending(summary)
  // Unverified releases stay in the order desk. They are not zero-quantity orders.
  if (!count && (summary.unknown || summary.invalid)) return null
  const recent = summary.latest
  return (
    <button className="order-link" onClick={open} data-pending={count > 0 || undefined}>
      {count
        ? tr('待下单 ', 'To order ') + count
        : summary.done
          ? tr('下单记录', 'Order history')
          : tr('无需下单', 'No order needed')}
      {pending(recent) > 0 && recent.seq > 1 && (
        <span>
          {' '}
          · V{recent.seq} {tr('新增放行', 'released')} {recent.total}
        </span>
      )}
      <ChevronRight size={13} />
    </button>
  )
}

function PendingFile({ id, totals, version }: { id: string; totals: OrderSummary; version?: string }) {
  const params = new URLSearchParams({ stamp: totals.stamp, lang: getLanguage(), version_id: version || '' })
  return (
    <FileDownloadLink
      href={BASE + '/batches/' + id + '/pending.xlsx?' + params}
      className="order-file"
      filename="pending.xlsx"
      title={tr('只导出未登记的剩余数量', 'Only outstanding quantities')}
    >
      {version
        ? tr('导出本版待下单', 'Export pending in this release')
        : tr('导出待下单清单', 'Export pending')}
    </FileDownloadLink>
  )
}

type Group = 'pending' | 'unknown' | 'all'
function PlanList({ plans, open, onLost }: {
  plans: BatchSummary[]
  open: (id: string) => void
  onLost?: (missing: Set<string>) => void
}) {
  const released = plans.filter((p): p is BatchSummary & { orders: OrderSummary } => !!p.orders)
  const [filter, setFilter] = useState<Group>(() =>
    released.some((p) => pending(p.orders))
      ? 'pending'
      : released.some((p) => p.orders.unknown || p.orders.invalid)
        ? 'unknown'
        : 'all',
  )
  const [query, setQuery] = useState('')
  const [limit, setLimit] = useState(30)
  const groups = [
    ['pending', tr('待下单', 'To order')],
    ['unknown', tr('待核对', 'Check')],
    ['all', tr('全部放行', 'All releases')],
  ] as const
  const selected = released
    .filter((p) =>
      [p.title, p.number, p.warehouse_name, p.owner_name, p.warehouse, warehouseName(p.warehouse_name)]
        .join(' ')
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
    )
    .sort((a, b) => (b.orders.latest.at || '').localeCompare(a.orders.latest.at || ''))
  const matches = (key: Group) =>
    selected.filter(
      ({ orders: c }) => key === 'all' || (key === 'unknown' ? c.unknown + c.invalid : pending(c)) > 0,
    )
  const visible = matches(filter)
  usePlanVisibility(onLost ? visible.slice(0, limit).map(p => p.id) : [], missing => onLost?.(missing))
  return (
    <>
      <div className="od-toolbar">
        <div className="od-tabs">
          {groups.map(([id, label]) => (
            <button
              key={id}
              aria-pressed={filter === id}
              onClick={() => {
                setFilter(id)
                setLimit(30)
              }}
            >
              {label} <b>{matches(id).length}</b>
            </button>
          ))}
        </div>
        <input
          type="search"
          aria-label={tr('查找放行计划', 'Find release')}
          placeholder={tr('计划、编号、仓库或计划员', 'Plan, number, warehouse or planner')}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value)
            setLimit(30)
          }}
        />
      </div>
      <div className="od-scroll od-plans">
        {visible.slice(0, limit).map((plan) => {
          const c = plan.orders
          const fresh = c.latest
          return (
            <article key={plan.id}>
              <div className="od-name">
                <button onClick={() => open(plan.id)}>{plan.title}</button>
                <small>
                  {warehouseName(plan.warehouse_name)} · {plan.number} · {plan.owner_name}
                </small>
                <small>
                  {tr('第 ', 'V')}
                  {fresh.seq}
                  {tr(' 版放行 ', ' released ')}
                  {fresh.total}
                  {tr(' 行', ' rows')} {fresh.at && ' · ' + formatReviewTime(fresh.at)}
                </small>
              </div>
              <div className="od-figures">
                <span>
                  {tr('已放行', 'Released')}
                  <b>{c.total}</b>
                </span>
                <span>
                  {tr('已下单', 'Ordered')}
                  <b>{c.done}</b>
                </span>
                <span className="od-accent">
                  {tr('待下单', 'To order')}
                  <b>{pending(c)}</b>
                </span>
                {!!(c.unknown + c.invalid) && (
                  <span className="od-warn">
                    {tr('待核对', 'Check')}
                    <b>{c.unknown + c.invalid}</b>
                  </span>
                )}
              </div>
              <div className="od-links">
                {!!pending(c) && <PendingFile id={plan.id} totals={c} />}
                <button className="secondary compact" onClick={() => open(plan.id)}>
                  {tr('下单明细', 'Order details')}
                  <ChevronRight size={14} />
                </button>
              </div>
            </article>
          )
        })}
        {!visible.length && (
          <p className="od-empty">
            <ClipboardList size={23} />
            {query
              ? tr('没有匹配的计划', 'No matching plans')
              : filter === 'pending'
                ? tr('没有待下单的计划', 'No pending orders')
                : tr('暂无对应计划', 'No plans in this view')}
          </p>
        )}
        {limit < visible.length && (
          <button className="text-button" onClick={() => setLimit((n) => n + 30)}>
            {tr('加载更多', 'Load more')}
          </button>
        )}
      </div>
      <div className="od-footer">
        {tr(
          '页签按计划计数，明细按物料行计数。清单只含各版剩余量，导出不会登记下单。',
          'Tabs count plans. Figures count lines. Downloads include balances across releases and do not record orders.',
        )}
      </div>
    </>
  )
}

export default function OrderDesk({ plans:given, loadAll, batch, version, close, changed }: Props) {
  const [orderPlans,setOrderPlans]=useState<BatchSummary[]>()
  const plans=given || orderPlans
  const [id, setId] = useState(batch)
  const [vid, setVid] = useState(version || '')
  const [report, setReport] = useState<Report | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [step, setStep] = useState(0)
  const [note, setNote] = useState('')
  const [editing, setEditing] = useState(false)
  const lock = useRef(false)
  const endpoint = '/batches/' + id + '/orders'
  function removePlans(missing: Set<string>) {
    setOrderPlans(rows => rows?.filter(p => !missing.has(p.id)))
    setStep(i => i + 1)
    changed()
  }
  usePlanVisibility(loadAll && id ? [id] : [], missing => {
    setReport(null)
    setId('')
    setVid('')
    setEditing(false)
    setNote('')
    setError(tr('计划已移入回收站或你已无权查看。', 'This plan was removed or you no longer have access.'))
    removePlans(missing)
  })
  useEffect(()=>{
    if(!loadAll)return
    const ctrl=new AbortController()
    api<BatchSummary[]>('/order-queue',undefined,'GET',undefined,ctrl.signal).then(result=>{
      if(!ctrl.signal.aborted)setOrderPlans(result)
    }).catch(e=>{if(!ctrl.signal.aborted)setError(e.message)})
    return ()=>ctrl.abort()
  },[loadAll,step])
  useEffect(() => {
    if (!id) return
    const ctrl = new AbortController()
    setReport(null)
    setError('')
    api<Report>(endpoint + '?version_id=' + encodeURIComponent(vid), undefined, 'GET', undefined, ctrl.signal)
      .then((data) => {
        if (!ctrl.signal.aborted) setReport(data)
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(e.message)
      })
    return () => ctrl.abort()
  }, [endpoint, id, vid, step])
  const current = report?.rounds.find((r) => r.id === report.version_id)
  function show(next: string, round = '') {
    if (lock.current) return
    setReport(null)
    setVid(round)
    setId(next)
    setNote('')
    setError('')
    setEditing(false)
  }
  async function submit(data: object, success: string) {
    if (!current || lock.current) return
    setError('')
    setNote('')
    setBusy(true)
    lock.current = true
    try {
      await api(endpoint, { ...data, revision: current.revision, version_id: current.id })
      setReport(null)
      setNote(success)
      setEditing(false)
      setVid(current.id)
      setStep((i) => i + 1)
      changed()
    } catch (e: any) {
      setError(
        e.status === 409
          ? tr(
              '记录已更新或超过剩余数量，请重新读取后核对。',
              'Order changed or exceeds the open quantity. Reload to check.',
            )
          : e.message,
      )
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  function reload() {
    setEditing(false)
    setNote('')
    setReport(null)
    setStep((i) => i + 1)
  }
  return (
    <Modal title={tr('下单管理', 'Order tracking')} wide closeDisabled={busy} onClose={close}>
      <div className="order-desk">
        {loadAll&&!id&&error&&<p role="alert">{error}</p>}
        {loadAll&&!id&&!plans&&!error&&<p>{tr('读取中…','Loading…')}</p>}
        {plans && (
          <div hidden={!!id}>
            <PlanList plans={plans} open={show} onLost={loadAll && !id ? removePlans : undefined} />
          </div>
        )}
        {id && (
          <>
            <div className="od-toolbar od-heading">
              {loadAll&&!id&&error&&<p role="alert">{error}</p>}
        {loadAll&&!id&&!plans&&!error&&<p>{tr('读取中…','Loading…')}</p>}
        {plans && (
                <button
                  className="icon-button"
                  disabled={busy || editing}
                  aria-label={tr('返回放行列表', 'Back to plans')}
                  onClick={() => show('')}
                >
                  <ArrowLeft size={17} />
                </button>
              )}
              <div className="od-name">
                <strong>{report?.title || tr('放行明细', 'Release details')}</strong>
                {report && (
                  <small>
                    {report.number} ·{' '}
                    {report.can_edit
                      ? tr(
                          '登记实际下单结果，不会向 ERP 发单',
                          'Log completed orders. No ERP orders are sent.',
                        )
                      : tr(
                          '只读 · 由当前计划负责人登记下单',
                          'Read only · orders are recorded by the plan owner',
                        )}
                  </small>
                )}
              </div>
              {report && current && (
                <>
                  <select
                    disabled={busy || editing}
                    value={current.id}
                    aria-label={tr('放行版本', 'Release version')}
                    onChange={(e) => show(id, e.target.value)}
                  >
                    {report.rounds.map((r) => (
                      <option key={r.id} value={r.id}>
                        V{r.seq} · {tr('放行 ', 'Released ')}
                        {r.total} ·{' '}
                        {r.verified ? tr('待下单 ', 'Pending ') + pending(r) : tr('待核对', 'Check')}
                      </option>
                    ))}
                  </select>
                  {!editing && !!pending(current) && (
                    <PendingFile id={id} version={current.id} totals={report.totals} />
                  )}
                </>
              )}
              {!editing && (
                <button
                  className="icon-button"
                  aria-label={tr('刷新下单记录', 'Refresh orders')}
                  disabled={busy}
                  onClick={reload}
                >
                  <RefreshCw size={16} />
                </button>
              )}
            </div>
            {error && (
              <div className="od-info" role="alert">
                <Notice message={error} tone="error" />
                <button className="text-button" disabled={busy} onClick={reload}>
                  {tr('重新读取', 'Reload')}
                </button>
              </div>
            )}
            {note && (
              <p className="od-info od-success" role="status">
                {note}
              </p>
            )}
            {!report && !error && (
              <p className="od-empty" role="status">
                {tr('正在读取放行明细…', 'Loading release…')}
              </p>
            )}
            {report && current && (
              <OrderRows
                key={current.id + ':' + current.revision}
                report={report}
                round={current}
                submit={submit}
                busy={busy}
                editing={(value) => {
                  setEditing(value)
                  setError('')
                  setNote('')
                }}
              />
            )}
          </>
        )}
      </div>
    </Modal>
  )
}
