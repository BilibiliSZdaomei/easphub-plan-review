import { Check, ChevronLeft, ChevronRight, Clock3 } from 'lucide-react'
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { tr } from './i18n'
import { reviewPercentage, type ReviewTotals } from './plan/workflow'
import { allowMotion } from './motion'
import { stageAction, type ReviewProgress as Group } from './plan/filterPins'
import './review-progress.css'

type Tab = (string | number)[]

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
export function ReviewStatus({
  focused,
  selecting,
  children,
}: {
  focused: boolean
  selecting: boolean
  children: ReactNode
}) {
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
    const selection = selecting ? plan.querySelector<HTMLElement>('.selection-bar') : null
    const measure = () => {
      const chrome = bar?.offsetHeight ?? 0
      const below =
        plan.getBoundingClientRect().bottom -
        grid.getBoundingClientRect().bottom +
        parseFloat(getComputedStyle(main).paddingBottom) +
        (footer?.getBoundingClientRect().height ?? 0)
      // Keep the selection actions below the sticky meter even at the bottom of the page.
      const height = chrome + status.offsetHeight + (selection?.offsetHeight ?? 0) + Math.ceil(below) + 8
      status.style.setProperty('--review-top', chrome + 'px')
      grid.style.setProperty('--review-reserved', height + 'px')
    }
    const observer = new ResizeObserver(measure)
    for (const element of [
      bar,
      status,
      selection,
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
  }, [focused, selecting])
  return (
    <div ref={ref} className="plan-review-status">
      {children}
    </div>
  )
}

export function HandoffProgress({
  data,
  progress,
  showLast = true,
}: {
  data?: Handoff
  progress: ReviewTotals
  showLast?: boolean
}) {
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
            {showLast && data.last_code && (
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

// Fit all categories at their natural widths first. When paging by whole columns,
// All may need an extra column for its two labelled stage buttons.
function CategoryStrip({ active, children }: { active: string; children: ReactNode[] }) {
  const strip = useRef<HTMLDivElement>(null)
  const [columns, setColumns] = useState(0)
  const [wideTotal, setWideTotal] = useState(false)
  const [edge, setEdge] = useState<'start' | 'end' | 'middle'>('start')
  useLayoutEffect(() => {
    const rail = strip.current!
    const frame = rail.parentElement!
    const cells = Array.from(rail.children, (group) => Array.from(group.children))
    function updateEdges() {
      const right = rail.scrollWidth - rail.clientWidth - rail.scrollLeft
      setEdge(rail.scrollLeft < 1 ? 'start' : right < 1 ? 'end' : 'middle')
    }
    function measure() {
      const widths = cells.map((items) => Math.max(...items.map((item) => item.getBoundingClientRect().width)))
      const fits = widths.reduce((sum, width) => sum + width, 0) <= frame.clientWidth
      const slot = Math.max(widths[0] / 2, ...widths.slice(1))
      const count = fits ? 0 : Math.max(1, Math.floor(rail.clientWidth / slot))
      setColumns(count)
      setWideTotal(count > 1 && widths[0] > rail.clientWidth / count)
      updateEdges()
    }
    const observer = new ResizeObserver(measure)
    observer.observe(rail)
    for (const item of cells.flat()) observer.observe(item)
    measure()
    rail.addEventListener('scroll', updateEdges, { passive: true })
    return () => {
      observer.disconnect()
      rail.removeEventListener('scroll', updateEdges)
    }
  }, [children.length])
  useLayoutEffect(() => {
    const rail = strip.current!
    const selected =
      rail.querySelector('button:focus[aria-pressed=true]')?.closest('.review-category') ??
      rail.querySelector('[data-active]')
    if (!columns || !selected) return
    const item = selected.getBoundingClientRect()
    const bounds = rail.getBoundingClientRect()
    const left = Math.max(0, item.right - bounds.right) || Math.min(0, item.left - bounds.left)
    if (Math.abs(left) > 1) rail.scrollBy({ left, behavior: allowMotion() ? 'smooth' : 'instant' })
  }, [active, columns, wideTotal])
  function advance(direction: number) {
    const rail = strip.current!
    rail.scrollBy({ left: direction * rail.clientWidth * 0.8, behavior: allowMotion() ? 'smooth' : 'instant' })
  }
  return (
    <div className="review-filters" data-usage-target="filter">
      {columns > 0 && (
        <button
          type="button"
          className="category-scroll"
          aria-label={tr('向左查看分类', 'Previous categories')}
          disabled={edge === 'start'}
          onClick={() => advance(-1)}
        >
          <ChevronLeft size={16} />
        </button>
      )}
      <div
        ref={strip}
        className="review-categories"
        role="group"
        aria-label={tr('物料状态', 'Material status')}
        data-columns={columns || undefined}
        data-wide-total={wideTotal || undefined}
        style={columns ? { gridAutoColumns: 100 / columns + '%' } : undefined}
      >
        {children}
      </div>
      {columns > 0 && (
        <button
          type="button"
          className="category-scroll"
          aria-label={tr('向右查看分类', 'Next categories')}
          disabled={edge === 'end'}
          onClick={() => advance(1)}
        >
          <ChevronRight size={16} />
        </button>
      )}
    </div>
  )
}

export function ReviewTabs({
  tabs,
  groups,
  selected,
  busy,
  onSelect,
}: {
  tabs: Tab[]
  groups?: Record<string, Group>
  selected: string
  busy: boolean
  onSelect: (key: string) => void
}) {
  const [category, suffix] = selected.split('/')
  const activeCategory = category === 'reviewed' ? 'all' : category
  const activeStage = category === 'reviewed' ? 'reviewed' : suffix
  const labels = { reviewed: tr('已审', 'Reviewed'), pending: tr('待审', 'Pending') }
  return (
    <CategoryStrip key={groups ? 'stages' : 'totals'} active={activeCategory}>
      {tabs.map(([id, label, total]) => {
        const key = String(id)
        const progress = groups?.[key] ?? { reviewed: 0, pending: 0 }
        const count = groups ? progress.reviewed + progress.pending : total
        const active = activeCategory === key
        return (
          <div key={key} className="review-category" data-active={active || undefined}>
            <button
              type="button"
              className="review-category-total"
              disabled={busy}
              aria-pressed={active && !activeStage}
              onClick={() => onSelect(key)}
            >
              <span>{label}</span>
              <b>{count}</b>
            </button>
            {groups && (
              <div className="review-stages">
                {(['reviewed', 'pending'] as const).map((stage) => {
                  const { pressed, next } = stageAction(key, stage, selected)
                  const name = `${label} · ${labels[stage]} ${progress[stage]}`
                  const Icon = stage === 'reviewed' ? Check : Clock3
                  return (
                    <button
                      key={stage}
                      type="button"
                      data-stage={stage}
                      aria-label={name}
                      title={name}
                      aria-pressed={pressed}
                      disabled={busy || (!progress[stage] && !pressed)}
                      onClick={() => onSelect(next)}
                    >
                      <Icon size={12} strokeWidth={stage === 'reviewed' ? 2.5 : 2} aria-hidden="true" />
                      {key === 'all' && <span>{labels[stage]}</span>}
                      <b>{progress[stage]}</b>
                    </button>
                  )
                })}
              </div>
            )}
          </div>
        )
      })}
    </CategoryStrip>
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
