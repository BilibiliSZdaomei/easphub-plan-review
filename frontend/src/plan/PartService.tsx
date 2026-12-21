import { useState, useContext, useEffect } from 'react'
import { ChartNoAxesCombined, ChevronDown, ExternalLink } from 'lucide-react'
import { api } from '../api'
import { WarehouseCatalog } from '../WarehouseLabel'
import { getLanguage, tr } from '../i18n'
import { appendPage, figures, type Evidence, type WindowDays } from './fulfillment'
import './part-service.css'

export function fulfillmentPath(version: string, rowId: string) {
  return '/versions/' + encodeURIComponent(version) + '/items/' + encodeURIComponent(rowId) + '/fulfillment'
}

export function fulfillmentError(reason: { detail?: { code?: string }; status?: number } | null) {
  return reason?.detail?.code || (reason?.status === 401 || reason?.status === 403 ? 'access' : 'offline')
}

export function fulfillmentMessage(code: string) {
  switch (code) {
    case 'unmapped':
      return tr('该仓库尚未关联满足率供货台账。', 'No fill rate ledger is linked to this warehouse yet.')
    case 'disabled':
    case 'configuration':
      return tr('尚未配置满足率服务，请联系管理员。', 'Ask your administrator to configure fulfillment.')
    case 'access':
      return tr('满足率服务未授权本次查询。', 'The fulfillment service denied access.')
    case 'incompatible':
      return tr('满足率接口或返回数据不匹配。', 'The fulfillment service returned incompatible data.')
    case 'expired':
      return tr('该快照已不可用，请重新查询。', 'This snapshot is unavailable. Query again.')
    case 'invalid_part':
      return tr('请先核对物料号。', 'Check the material code.')
    default:
      return tr('暂时无法连接满足率服务。', 'Fulfillment service unavailable.')
  }
}

type Props = { warehouse: string; version: string; rowId: string }
export default function PartService({ warehouse, version, rowId }: Props) {
  const market = useContext(WarehouseCatalog).find((w) => w.code === warehouse)?.market
  const [open, setOpen] = useState(false)
  return (
    <details className="part-service" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        <ChartNoAxesCombined size={16} />
        {tr('满足率与缺件订单', 'Fill rate & misses')}
        <span>{market}</span>
        <ChevronDown size={15} />
      </summary>
      {open && (
        <EvidencePanel path={fulfillmentPath(version, rowId)} market={market} />
      )}
    </details>
  )
}

function EvidencePanel({ path, market }: { path: string; market?: string }) {
  const [period, setPeriod] = useState<WindowDays>(30)
  const [data, setData] = useState<Evidence>()
  const [request, setRequest] = useState<{ snapshot?: string; offset?: number }>({})
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    const ctrl = new AbortController()
    const query = request.snapshot
      ? '?' + new URLSearchParams({ snapshot: request.snapshot, offset: String(request.offset) })
      : ''
    setError('')
    setLoading(true)
    // Only an explicit "load more" keeps the old snapshot, including while switching windows.
    const previous = request.snapshot ? data : undefined
    if (!previous) setData(undefined)
    api<Evidence>(path + query, undefined, 'GET', undefined, ctrl.signal)
      .then((next) => {
        if (!ctrl.signal.aborted) setData(previous ? appendPage(previous, next) : next)
      })
      .catch((reason) => {
        if (ctrl.signal.aborted) return
        setError(fulfillmentError(reason))
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false)
      })
    return () => ctrl.abort()
  }, [path, request])
  const info = data && figures(data, period)
  const message = error && (
    <div className="part-status" role="status">
      {fulfillmentMessage(error)}
      <button
        type="button"
        className="text-button"
        onClick={() => setRequest(error === 'expired' ? {} : { ...request })}
      >
        {tr('重试', 'Retry')}
      </button>
    </div>
  )
  if (!data || !info) return message || <p role="status">{tr('正在核对满足率…', 'Checking fill rate…')}</p>
  return (
    <div className="part-figures" aria-busy={loading}>
      <div>
        <small>
          {tr(data.country, market || data.country)} ·{' '}
          {data.scope === 'stock' ? tr('本仓', 'Local') : tr('合仓', 'Combined')} ·{' '}
          {tr('净备件', 'Net spares')}
          {data.preview && <b className="part-preview">{tr('预览', 'Preview')}</b>}
        </small>
        {([30, 90] as const).map((n) => (
          <button key={n} type="button" aria-pressed={n === period} onClick={() => setPeriod(n)}>
            {n}
            {tr('天', 'd')}
          </button>
        ))}
      </div>
      <div aria-live="polite">
        <strong>{info.percent ?? '—'}</strong>
        <span>
          {tr('满足 ', 'Filled ')}
          {info.met} / {info.total} · {tr('未满足 ', 'Missed ')}
          {info.missed}
        </span>
      </div>
      {!!info.unknown && (
        <small>
          {info.unknown}
          {tr(' 行缺少判定，暂不显示比例', ' unclassified lines, rate unavailable')}
        </small>
      )}
      {!info.total && <small>{tr('区间内没有匹配的有效行', 'No eligible lines in range')}</small>}
      <small>
        {info.start} — {data.cutoff} · {tr('按订单行', 'Order lines')}
      </small>
      {!!info.missed && (
        <details>
          <summary>
            {tr('核对未满足订单', 'Inspect missed lines')} · {info.missed}
          </summary>
          <ol>
            {info.orders.map((m) => (
              <li key={m.id}>
                {m.day}　{m.order || '—'}
              </li>
            ))}
          </ol>
          {info.more && !error && (
            <button
              type="button"
              className="text-button"
              disabled={loading}
              onClick={() => setRequest({ snapshot: data.snapshot, offset: data.misses.length })}
            >
              {loading ? tr('加载中…', 'Loading…') : tr('加载更多', 'Load more')} · {info.orders.length}/
              {info.missed}
            </button>
          )}
        </details>
      )}
      {message}
      <small>
        {tr('快照 ', 'Snapshot ')}
        {data.snapshot}
      </small>
      {data.export_url && (
        <a
          href={data.export_url + (getLanguage() === 'en' ? '&lang=en' : '')}
          target="_blank"
          rel="noopener noreferrer"
        >
          {tr('导出此料号全部有效明细', 'Export all eligible lines for part')} <ExternalLink size={13} />
        </a>
      )}
    </div>
  )
}
