import { Check } from 'lucide-react'
import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { tr } from './i18n'
import { reviewPercentage, type ReviewTotals } from './plan/workflow'
import './review-progress.css'

type Progress = Pick<ReviewTotals, 'reviewed' | 'total'>

export function ReviewProgress({ reviewed, total }: Progress) {
  const percentage = reviewPercentage(reviewed, total)
  const pending = total - reviewed
  const complete = total > 0 && pending === 0
  const label = tr('复审进度', 'Review progress')
  const summary = tr(
    `本版已复审 ${reviewed}/${total} 行，待审 ${pending} 行`,
    `Reviewed ${reviewed} of ${total} lines in this version, ${pending} pending`,
  )
  return (
    <div className="review-progress-meter" data-complete={complete || undefined} title={summary}>
      <span className="review-progress-label">{label}</span>
      <span className="review-track">
        <progress
          aria-label={label}
          aria-valuetext={percentage + ' · ' + summary}
          value={reviewed}
          max={total || 1}
        />
        <span aria-hidden="true" style={{ transform: 'scaleX(' + (total ? reviewed / total : 0) + ')' }} />
      </span>
      <strong key={reviewed}>{percentage}</strong>
    </div>
  )
}

type Handoff = {
  rejected: number
  exceptions: number
  last_code?: string
  last_reviewer?: string
}
// Reserve the space above and below the scrolling grid, even when the footer
// wraps after a save. This avoids hiding column headers behind the pinned meter.
export function ReviewStatus({ focused, children }: { focused: boolean; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (focused || !ref.current) return
    const status = ref.current
    const plan = status.closest<HTMLElement>('.plan-view')
    const main = status.closest<HTMLElement>('.main-content')
    const grid = plan?.querySelector<HTMLElement>('.plan-scroll')
    if (!plan || !main || !grid) return

    const bar = main.parentElement?.querySelector<HTMLElement>('.ea-topbar')
    const footer = main.nextElementSibling
    const measure = () => {
      const chrome = bar?.offsetHeight ?? 0
      const below =
        plan.getBoundingClientRect().bottom -
        grid.getBoundingClientRect().bottom +
        parseFloat(getComputedStyle(main).paddingBottom) +
        (footer?.getBoundingClientRect().height ?? 0)
      const height = chrome + status.offsetHeight + Math.ceil(below) + 8
      status.style.setProperty('--review-top', chrome + 'px')
      grid.style.setProperty('--review-reserved', height + 'px')
    }
    const observer = new ResizeObserver(measure)
    for (const element of [
      bar,
      status,
      plan.querySelector('.table-footer'),
      plan.querySelector('.plan-bottom-note'),
      footer,
    ]) {
      if (element) observer.observe(element)
    }
    measure()
    return () => {
      observer.disconnect()
      status.style.removeProperty('--review-top')
      grid.style.removeProperty('--review-reserved')
    }
  }, [focused])
  return (
    <div ref={ref} className="plan-review-status">
      {children}
    </div>
  )
}

export function HandoffProgress({ data, progress }: { data?: Handoff; progress: ReviewTotals }) {
  const { reviewed, total, pending } = progress
  return (
    <div className="review-progress-row">
      <ReviewProgress reviewed={reviewed} total={total} />
      <div className="qa-amounts qa-handoff">
        <span>
          {tr('已审', 'Reviewed')} {reviewed} / {total}
        </span>
        {total > 0 && pending === 0 ? (
          <b className="review-progress-done">
            <Check size={14} aria-hidden="true" />
            {tr('待终审', 'Ready for final review')}
          </b>
        ) : (
          <b>
            {tr('待审', 'Pending')} {pending}
          </b>
        )}
        {data && (
          <>
            <span>
              {tr('不批准', 'Rejected')} {data.rejected}
            </span>
            <span>
              {tr('例外', 'Exceptions')} {data.exceptions}
            </span>
            {data.last_code && (
              <span className="review-last-line" title={data.last_code + ' · ' + data.last_reviewer}>
                {tr('上次处理', 'Last reviewed')} {data.last_code} · {data.last_reviewer}
              </span>
            )}
          </>
        )}
      </div>
    </div>
  )
}

export function ProgressStrip({ counts }: { counts: ReviewTotals }) {
  const parts = [
    tr(`已审 ${counts.reviewed}/${counts.total} 行`, `${counts.reviewed}/${counts.total} reviewed`),
    tr(`待审 ${counts.pending}`, `${counts.pending} pending`),
    tr(`批准 ${counts.approved}`, `${counts.approved} approved`),
    tr(`例外批准 ${counts.exception}`, `${counts.exception} exceptions`),
    tr(`不批准 ${counts.rejected}`, `${counts.rejected} rejected`),
  ]
  if (counts.returned) parts.push(tr(`退回修改 ${counts.returned}`, `${counts.returned} changes requested`))
  return (
    <div className="review-counts">
      {parts.map((part, i) => (i === 0 ? <strong key={i}>{part}</strong> : <span key={i}>{part}</span>))}
    </div>
  )
}
