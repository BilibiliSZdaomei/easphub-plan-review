import { ExternalLink } from 'lucide-react'
import { planStateLabel } from '../api'
import { tr } from '../i18n'
import type { BatchSummary } from './types'
import './period-peers.css'

export default function PeriodPeers({
  items,
  warehouse,
  period,
}: {
  items: BatchSummary[]
  warehouse: string
  period: string
}) {
  const peers = items.filter((b) => b.warehouse === warehouse && b.period === period)
  if (!peers.length) return null
  return (
    <details className="period-peers" key={warehouse + period} open={peers.length <= 3}>
      <summary>
        {tr('查看已有计划', 'Open existing plans')} · {peers.length}
      </summary>
      {peers.map((b) => (
        <a key={b.id} rel="noopener" href={'?plan=' + encodeURIComponent(b.id)} target="_blank">
          <span>
            <strong>{b.title}</strong>
            <small>
              {b.number} · V{b.version} · {b.summary.total} {tr('行', 'rows')}
            </small>
          </span>
          <span>{planStateLabel(b.state)}</span>
          <ExternalLink size={15} aria-label={tr('新标签打开', 'Open in new tab')} />
        </a>
      ))}
    </details>
  )
}
