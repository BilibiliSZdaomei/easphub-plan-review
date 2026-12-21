import { useEffect, useState } from 'react'
import { ChevronDown, ListFilter } from 'lucide-react'
import { api, labels } from './api'
import { systemText, tr } from './i18n'
import { ToolMenu } from './plan/ToolMenu'
import './quantity-impact.css'

export function PurposePicker({
  toolbar = false,
  selected,
  disabled,
  change,
}: {
  toolbar?: boolean
  selected: string
  disabled: boolean
  change: (filter: string) => void
}) {
  const choices: Record<string, string> = {
    unanswered: tr('退回未改', 'Unanswered'),
    trial: tr('试算有差异', 'Trial differs'),
    air: tr('有空运', 'Air'),
    value: tr('金额或体积标记', 'Value or volume'),
    ABOVE: tr('超储', 'Overstock'),
    BELOW: tr('缺量', 'Shortfall'),
  }
  const parts = selected.startsWith('any:') ? selected.split('/')[0].slice(4).split(',') : []
  const title = tr('组合待审条件', 'Combine pending filters')
  const description = parts.map((k) => choices[k]).join(' / ')
  const picker = (
    <div className="qa-picker">
      <span>{tr('符合任一条件，按原顺序', 'Match any, in input order')}</span>
      {Object.entries(choices).map(([key, name]) => (
        <button
          key={key}
          className="secondary"
          disabled={disabled}
          aria-pressed={parts.includes(key)}
          onClick={() => {
            const a = parts.includes(key) ? parts.filter((k) => k !== key) : [...parts, key]
            change(a.length ? 'any:' + a.join(',') + '/pending' : 'all')
          }}
        >
          {name}
        </button>
      ))}
      <button className="text-button" disabled={disabled} onClick={() => change('all')}>
        {tr('清空', 'Clear')}
      </button>
    </div>
  )
  if (toolbar) {
    return (
      <ToolMenu
        kind="filters"
        label={title}
        description={description || undefined}
        active={parts.length > 0}
        disabled={disabled}
        trigger={
          <>
            <ListFilter size={15} />
            <span>{title}</span>
            {parts.length > 0 && <b>{parts.length}</b>}
            <ChevronDown size={14} />
          </>
        }
      >
        {() => picker}
      </ToolMenu>
    )
  }
  return (
    <details className="qa-purpose">
      <summary>
        {title}
        {description && ' · ' + description}
      </summary>
      {picker}
    </details>
  )
}

export function natural(seconds: number | null) {
  if (seconds == null) return tr('时长未知', 'Time unknown')
  const m = Math.floor(seconds / 60),
    h = Math.floor(m / 60),
    d = Math.floor(h / 24)
  return d
    ? tr(d + ' 天 ' + (h % 24) + ' 小时', d + 'd ' + (h % 24) + 'h')
    : h
      ? tr(h + ' 小时 ' + (m % 60) + ' 分', h + 'h ' + (m % 60) + 'm')
      : m
        ? tr(m + ' 分钟', m + 'm')
        : tr('不足 1 分钟', '< 1m')
}

export function StageTime({
  state,
  seconds,
  queue,
}: {
  state: string
  seconds: number | null
  queue: number | null
}) {
  const stage: Record<string, string> = {
    FINAL_REVIEW: tr('领取至今', 'Since claim'),
    SUBMITTED: tr('等领取', 'Awaiting claim'),
    IN_REVIEW: tr('复审中', 'In review'),
    RETURNED: tr('等重提', 'Awaiting revision'),
    DRAFT: tr('草稿', 'Draft'),
  }
  if (!stage[state]) return null
  return (
    <small title={tr('自然时长，含周末及非工作时间', 'Elapsed time, including weekends and time off')}>
      {stage[state]} · {natural(seconds)}
      {queue != null && (
        <>
          {' '}
          · {tr('领取前', 'Before claim')} {natural(queue)}
        </>
      )}
    </small>
  )
}

type Preview = {
  rule: string
  rule_id: string
  months: string[]
  total: number
  existing: string[]
  snapshot_date: string | null
  warehouse: string
  period: string
}
export function CreationPreview({
  warehouse,
  period,
  snapshot,
  copy,
  onRule,
}: {
  warehouse: string
  period: string
  snapshot?: string
  copy?: boolean
  onRule?: (id: string) => void
}) {
  const [data, setData] = useState<Preview>(),
    [error, setError] = useState('')
  useEffect(() => {
    setData(undefined)
    setError('')
    onRule?.('')
    if (!warehouse || !period) return
    const c = new AbortController()
    const t = setTimeout(
      () =>
        api<Preview>(
          '/plan-preview?' + new URLSearchParams({ warehouse, period, snapshot_id: snapshot || '' }),
          undefined,
          'GET',
          undefined,
          c.signal,
        )
          .then((v) => {
            if (!c.signal.aborted) {
              setData(v)
              onRule?.(v.rule_id)
            }
          })
          .catch((e) => {
            if (!c.signal.aborted) setError(e.message)
          }),
      120,
    )
    return () => {
      clearTimeout(t)
      c.abort()
    }
  }, [warehouse, period, snapshot, onRule])
  if (!warehouse || !period) return null
  return (
    <section className="qa-impact" aria-live="polite">
      {error ||
        (!data ? (
          tr('核对计划依据…', 'Checking plan basis…')
        ) : (
          <>
            <strong>
              {warehouse} · {period} · {data.rule}
            </strong>
            <div>
              {tr('销量', 'Sales')} {data.months[0]} – {data.months[5]} · {tr('快照', 'Snapshot')}{' '}
              {data.snapshot_date || tr('未关联', 'None')}
            </div>
            {data.total > 0 && (
              <p>
                {tr(
                  '同仓同期已有 ' + data.total + ' 份计划，可继续创建',
                  'Same period and warehouse: ' + data.total + ' plans. You can still create another.',
                )}{' '}
                · {data.existing.join(' / ')}
              </p>
            )}
            {copy && (
              <small>
                {tr(
                  '沿用原版物料、输入数据和数量。按当前标准重算，审批和放行需重新办理。',
                  'Reuse materials, inputs and quantities. Recalculate with current rules. Reviews and releases start over.',
                )}
              </small>
            )}
          </>
        ))}
    </section>
  )
}

type Line = {
  code: string
  id: string | null
  kind: string
  carried: boolean
  returned: boolean
  decided: boolean
  before: (string | null)[]
  after: (string | null)[]
  unit: string
  old_unit: string
  trial: string | null
  trial_air: string | null
  status: string
  reason: string | null
  feedback: boolean
  source_seq: number | null
  source_reviewer: string | null
  note: string | null
  changed: string[]
}
type Comparison = {
  seq: number
  split: boolean
  counts: Record<string, number>
  pending: number
  carried: number
  items: Line[]
}
export function ReturnChanges({
  id,
  revision,
  focus,
}: {
  id: string
  revision: number
  focus: (id: string) => void
}) {
  const [open, setOpen] = useState(false),
    [data, setData] = useState<Comparison>(),
    [error, setError] = useState(''),
    [filter, setFilter] = useState('returned'),
    [page, setPage] = useState(0)
  useEffect(() => {
    if (!open) return
    setPage(0)
    setData(undefined)
    setError('')
    const c = new AbortController()
    api<Comparison>(
      '/versions/' + id + '/responses?revision=' + revision,
      undefined,
      'GET',
      undefined,
      c.signal,
    )
      .then((v) => {
        if (!c.signal.aborted) {
          setData(v)
          // A whole return can contain both new requests and older feedback.
          const mixed = v.items.some((i) => i.feedback && !i.returned)
          setFilter(!mixed && v.items.some((i) => i.returned) ? 'returned' : 'all')
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e.message)
      })
    return () => c.abort()
  }, [open, id, revision])
  const kinds: Record<string, string> = {
    returned: tr('退回行', 'Returned'),
    feedback: tr('有历史意见', 'Prior feedback'),
    unanswered: tr('尚未回应', 'Unanswered'),
    quantity: tr('已改量', 'Quantity'),
    basis: tr('仅改依据', 'Basis'),
    note: tr('补说明', 'Explanation'),
    added: tr('新增', 'Added'),
    removed: tr('移除', 'Removed'),
    released: tr('上版放行', 'Released'),
    same: tr('无改动', 'Unchanged'),
    all: tr('全部', 'All'),
  }
  const items =
    data?.items.filter((i) => filter === 'all' ||
      (filter === 'returned' || filter === 'feedback' ? i[filter] : i.kind === filter)) ||
    []
  const qty = (a: Line['after'], u: string) =>
    a.every((v) => v == null) ? '—' : a.map((v) => v ?? '—').join(' / ') + ' ' + u
  return (
    <details className="qa-impact qa-response" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>{tr('上版意见与本轮修改', 'Previous feedback and changes')}</summary>
      {error ||
        (!data ? (
          tr('正在核对…', 'Checking…')
        ) : (
          <>
            <p>
              V{data.seq} · {data.split ? tr('分批退回', 'Partial release') : tr('整版退回', 'Full return')} ·{' '}
              {tr('沿用决定', 'Carried decisions')} {data.carried} · {tr('待审', 'Pending')} {data.pending}
            </p>
            <div className="qa-picker">
              {Object.entries(kinds).map(([k, label]) => {
                const count =
                  k === 'all'
                    ? data.items.length
                    : k === 'returned' || k === 'feedback'
                      ? data.items.filter((i) => i[k]).length
                      : data.counts[k]
                return (
                  !!count && (
                    <button
                      key={k}
                      type="button"
                      className="secondary"
                      aria-pressed={filter === k}
                      onClick={() => {
                        setFilter(k)
                        setPage(0)
                      }}
                    >
                      {label} {count}
                    </button>
                  )
                )
              })}
            </div>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    {[
                      tr('物料', 'Part'),
                      tr('上版海 / 空', 'Old sea / air'),
                      tr('上版调整海 / 空', 'Revised sea / air'),
                      tr('复审意见', 'Feedback'),
                      tr('本版海 / 空', 'New sea / air'),
                      tr('修改结果', 'Response'),
                      tr('数量结论', 'Result'),
                    ].map((s) => (
                      <th key={s}>{s}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {items.slice(page * 10, page * 10 + 10).map((i) => (
                    <tr key={i.id ?? 'removed:' + i.code}>
                      <td>
                        {i.id ? (
                          <button className="text-button" onClick={() => focus(i.id!)}>
                            {i.code}
                          </button>
                        ) : (
                          i.code
                        )}
                      </td>
                      <td>{qty(i.before, i.old_unit)}</td>
                      <td>{i.trial ?? '—'} / {i.trial_air ?? '—'}</td>
                      <td>
                        {i.reason && i.source_seq && (
                          <small className="feedback-origin">
                            {['V' + i.source_seq, i.source_reviewer].filter(Boolean).join(' · ')}
                          </small>
                        )}
                        {i.reason || '—'}
                      </td>
                      <td>{qty(i.after, i.unit)}</td>
                      <td>
                        {kinds[i.kind]}
                        {i.carried ? ' · ' + tr('沿用', 'Carried') : ''}
                        <small>{i.note}</small>
                      </td>
                      <td>{systemText(labels[i.status] || i.status || '—')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {items.length > 10 && (
              <div className="actions">
                <button disabled={!page} onClick={() => setPage(page - 1)}>
                  ‹
                </button>
                {page + 1} / {Math.ceil(items.length / 10)}
                <button disabled={(page + 1) * 10 >= items.length} onClick={() => setPage(page + 1)}>
                  ›
                </button>
              </div>
            )}
          </>
        ))}
    </details>
  )
}
