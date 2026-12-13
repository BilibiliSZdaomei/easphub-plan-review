import { useState, useEffect } from 'react'
import { ArrowRight, X, CheckCircle2 } from 'lucide-react'
import { api } from '../api'
import { tr, warehouseName } from '../i18n'
import type { BatchSummary } from '../workspace/types'
import { reviewAccess } from './workflow'
import './next-review.css'

export default function NextReview({
  uid,
  completed,
  jump,
  back,
}: {
  uid: string
  completed: string
  jump: (id: string) => void
  back: () => void
}) {
  const [items, setItems] = useState<BatchSummary[]>(),
    [hidden, setHidden] = useState(false)
  const [error, setError] = useState(false)
  useEffect(() => {
    const c = new AbortController()
    api<BatchSummary[]>('/batches', undefined, 'GET', undefined, c.signal)
      .then((data) => {
        if (c.signal.aborted) return
        const list = data.filter((b) => {
          const a = reviewAccess(b, uid, true)
          return b.id !== completed && (a.reviewing || a.canClaim)
        })
        list.sort(
          (a, b) =>
            Number(b.reviewer_id === uid) - Number(a.reviewer_id === uid) ||
            (b.stage_seconds ?? 0) - (a.stage_seconds ?? 0),
        )
        setItems(list)
      })
      .catch(() => {
        if (!c.signal.aborted) setError(true)
      })
    return () => c.abort()
  }, [uid, completed])
  const next = items?.[0]
  if (hidden) return null
  return (
    <div className="next-review">
      <CheckCircle2 size={18} />
      <div role="status">
        <strong>
          {error
            ? tr('未能刷新队列', 'Queue unavailable')
            : !items
              ? tr('正在核对下一份…', 'Checking for work…')
              : next
                ? tr('还有 ', 'Remaining: ') + items.length + tr(' 份可处理', ' plans')
                : tr('当前待审队列已清空', 'Review queue complete')}
        </strong>
        {next && (
          <small>
            {warehouseName(next.warehouse_name)} · {next.title} · {tr('待审 ', 'Pending ')}
            {next.summary.total - next.summary.reviewed}/{next.summary.total}
          </small>
        )}
      </div>
      <button className="text-button" onClick={back}>
        {tr('返回列表', 'Back to list')}
      </button>
      {next && (
        <button className="secondary compact" onClick={() => jump(next.id)}>
          {next.reviewer_id === uid
            ? tr('继续下一份', 'Resume next')
            : tr('查看待领取计划', 'View unclaimed')}
          <ArrowRight size={14} />
        </button>
      )}
      <button
        className="icon-button"
        aria-label={tr('关闭接续提示', 'Dismiss next step')}
        onClick={() => setHidden(true)}
      >
        <X size={15} />
      </button>
    </div>
  )
}
