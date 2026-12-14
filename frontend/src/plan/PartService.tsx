import { useState, useContext, useEffect } from 'react'
import { ChartNoAxesCombined, ExternalLink } from 'lucide-react'
import { WarehouseCatalog } from '../WarehouseLabel'
import { tr } from '../i18n'
import { extract, markets, ownStock, recent, type Page, type LedgerRow } from './fulfillment'
import './part-service.css'

// Same-origin gateway so only the fulfillment service handles its own authentication.
const prefix = import.meta.env.VITE_FULFILLMENT_BASE_PATH || '/apps/fulfillment'
async function json<T>(url: string, signal: AbortSignal): Promise<T> {
  if (!/^\/(?:[a-z0-9_-]+\/)*[a-z0-9_-]+$/i.test(prefix)) throw Error('prefix')
  const resp = await fetch(prefix + url, { signal, credentials: 'same-origin', redirect: 'error' })
  if (!resp.ok) throw Error(String(resp.status))
  return resp.json()
}
async function read(country: string, sku: string, signal: AbortSignal) {
  const params = new URLSearchParams({
    country,
    sku,
    category: 'spare',
    warehouse_scope: 'primary',
    size: '200',
  })
  let snapshot = '',
    total = 0
  const rows: LedgerRow[] = []
  for (let page = 1; ; page++) {
    params.set('page', String(page))
    const data = await json<Page>('/api/details?' + params, signal)
    if (
      !data.snapshot ||
      data.page !== page ||
      !Number.isInteger(data.total) ||
      data.total < 0 ||
      (page > 1 && (data.snapshot !== snapshot || total !== data.total))
    )
      throw Error('page')
    snapshot = data.snapshot
    total = data.total
    if (total > 10000) throw Error('size')
    params.set('snapshot', snapshot)
    rows.push(...extract(data, country, sku))
    if (rows.length === total) break
    if (!data.rows.length || rows.length > total) throw Error('incomplete')
  }
  if (new Set(rows.map((r) => r.id)).size !== total) throw Error('duplicates')
  const summary = await json<{
    cutoff: string
    preview: boolean
    formal_ready: boolean
    history_confirmed: boolean
  }>('/api/summary?' + new URLSearchParams({ snapshot }), signal)
  if (!/^\d{4}-\d\d-\d\d$/.test(summary.cutoff)) throw Error('summary')
  const range = (n: number) => recent(rows, summary.cutoff, n)
  params.delete('page')
  params.delete('size')
  return {
    snapshot,
    cutoff: summary.cutoff,
    preview: summary.preview !== false || !summary.formal_ready || !summary.history_confirmed,
    periods: { 30: range(30), 90: range(90) },
    link: prefix + '/export.csv?' + params,
  }
}
export default function PartService({ warehouse, code }: { warehouse: string; code: string }) {
  const group = useContext(WarehouseCatalog).find((w) => w.code === warehouse)
  const country = markets[group?.market?.toUpperCase() || '']
  const [open, setOpen] = useState(false),
    [period, setPeriod] = useState<30 | 90>(30),
    [retry, setRetry] = useState(0)
  const [data, setData] = useState<Awaited<ReturnType<typeof read>>>(),
    [error, setError] = useState('')
  useEffect(() => {
    if (!open || !country) return
    const ctrl = new AbortController()
    setError('')
    setData(undefined)
    read(country, code, ctrl.signal)
      .then((d) => {
        if (!ctrl.signal.aborted) setData(d)
      })
      .catch((e: Error) => {
        if (!ctrl.signal.aborted) setError(e.message)
      })
    return () => ctrl.abort()
  }, [country, code, open, retry])
  const info = data?.periods[period]
  return (
    <details className="part-service" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        <ChartNoAxesCombined size={16} />
        {tr('满足率与缺件订单', 'Fill rate & misses')}
        <span>{group?.market}</span>
      </summary>
      {open &&
        (!country ? (
          <p>{tr('未配置对应的供货市场', 'No supply market mapped')}</p>
        ) : error ? (
          <div role="status">
            {error === 'size'
              ? tr('明细超过 1 万行，请到满足率系统核对', 'Over 10,000 lines. Use the fulfillment service.')
              : tr('暂时无法核对满足率，请检查服务或访问权限。', 'Check fulfillment access or availability.')}
            <button type="button" className="text-button" onClick={() => setRetry(retry + 1)}>
              {tr('重试', 'Retry')}
            </button>
          </div>
        ) : data && info ? (
          <div className="part-figures">
            <div>
              <small>
                {tr(country, group?.market || country)} ·{' '}
                {ownStock(country) ? tr('本仓', 'Local') : tr('合仓', 'Combined')} ·{' '}
                {tr('净备件', 'Net spares')}
                {data.preview && tr(' · 预览', ' · Preview')}
              </small>
              {([30, 90] as const).map((n) => (
                <button key={n} type="button" aria-pressed={n === period} onClick={() => setPeriod(n)}>
                  {n}
                  {tr('天', 'd')}
                </button>
              ))}
            </div>
            <div>
              <strong>{info.percent || '—'}</strong>
              <span>
                {tr('满足 ', 'Filled ')}
                {info.met} / {info.known + info.unknown} · {tr('未满足 ', 'Missed ')}
                {info.missed.length}
              </span>
            </div>
            {!!info.unknown && (
              <small>
                {info.unknown}
                {tr(' 行缺少判定，暂不显示比例', ' unknown lines, rate unavailable')}
              </small>
            )}
            {!info.known && !info.unknown && (
              <small>{tr('区间内没有匹配的有效行', 'No eligible lines in range')}</small>
            )}
            <small>
              {info.start} — {data.cutoff} · {tr('按订单行', 'Order lines')}
            </small>
            {!!info.missed.length && (
              <details>
                <summary>{tr('核对未满足订单', 'Inspect missed lines')}</summary>
                <ol>
                  {[...info.missed].reverse().map((m) => (
                    <li key={m.id}>
                      {m.day}　{m.order}
                    </li>
                  ))}
                </ol>
              </details>
            )}
            <small>
              {tr('快照 ', 'Snapshot ')}
              {data.snapshot}
            </small>
            <a href={data.link} target="_blank" rel="noopener">
              {tr('导出此料号全部有效明细', 'Export all eligible lines for part')} <ExternalLink size={13} />
            </a>
          </div>
        ) : (
          <p role="status">{tr('正在核对满足率…', 'Checking fill rate…')}</p>
        ))}
    </details>
  )
}
