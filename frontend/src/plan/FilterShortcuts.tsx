import { Fragment, useLayoutEffect, useRef, useState } from 'react'
import { Check, ChevronDown, ChevronLeft, ChevronRight, ChevronsLeft, Clock3, Pin } from 'lucide-react'
import { tr } from '../i18n'
import { MotionGroup } from '../MotionGroup'
import { stageAction, type ReviewProgress, type Shortcut } from './filterPins'
import './filter-pins.css'

type EditorProps = {
  choices: Shortcut[]
  pinned: Shortcut[]
  primary: string[]
  onApply: (keys: Set<string>) => void
}

export function FilterPinEditor({ choices, pinned, primary, onApply }: EditorProps) {
  const [draft, setDraft] = useState<Set<string> | null>(null)
  const ids = (items: Shortcut[]) => new Set(items.filter((t) => t.key !== 'all').map((t) => t.key))
  const full = draft?.size === choices.length
  return (
    <details
      className="filter-pin-editor"
      onToggle={(event) => setDraft(event.currentTarget.open ? ids(pinned) : null)}
    >
      <summary>
        <Pin size={14} aria-hidden="true" />
        {tr('常驻筛选', 'Pinned filters')}
        <span>{draft?.size ?? pinned.length - 1}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </summary>
      {draft && (
        <>
          <div className="pin-editor-tools">
            <button type="button" onClick={() => setDraft(full ? new Set() : ids(choices))}>
              {full ? tr('取消全选', 'Clear all') : tr('全选', 'Select all')}
            </button>
            <button type="button" onClick={() => setDraft(new Set(primary.filter((id) => id !== 'all')))}>
              {tr('恢复默认', 'Reset to default')}
            </button>
          </div>
          <div className="pin-editor-choices">
            {choices.map(({ key, label }) => (
              <label key={key}>
                <input
                  type="checkbox"
                  checked={draft.has(key)}
                  onChange={(e) => {
                    const next = new Set(draft)
                    if (e.target.checked) next.add(key)
                    else next.delete(key)
                    setDraft(next)
                  }}
                />
                {label}
              </label>
            ))}
          </div>
          <div className="pin-editor-footer">
            <small>{tr('「全部」始终显示', 'All always stays visible')}</small>
            <button type="button" className="primary compact" onClick={() => onApply(draft)}>
              {tr('完成', 'Done')}
            </button>
          </div>
        </>
      )}
    </details>
  )
}

type BarProps = {
  selected: string
  busy: boolean
  items: Shortcut[]
  extraCount: number
  folded: boolean
  onSelect: (key: string) => void
  onFold: () => void
}

type StageProps = Pick<BarProps, 'selected' | 'busy' | 'onSelect'> & {
  category: string
  label: string
  progress: ReviewProgress
  inline?: boolean
}

export function ReviewStageButtons({
  category,
  label,
  progress,
  selected,
  busy,
  onSelect,
  inline,
}: StageProps) {
  return (['reviewed', 'pending'] as const).map((stage) => {
    const { pressed, next } = stageAction(category, stage, selected)
    const name = stage === 'reviewed' ? tr('已审', 'Reviewed') : tr('待审', 'Pending')
    const caption = label + ' · ' + name + ' ' + progress[stage]
    const Icon = stage === 'reviewed' ? Check : Clock3
    return (
      <button
        key={stage}
        type="button"
        data-stage={stage}
        aria-label={caption}
        title={inline ? caption : undefined}
        aria-pressed={pressed}
        disabled={busy || (!progress[stage] && !pressed)}
        onClick={() => onSelect(next)}
      >
        {inline && <Icon size={13} aria-hidden="true" />}
        {inline && category === 'all' && name + ' '}
        {progress[stage]}
      </button>
    )
  })
}

export function FilterShortcuts({ selected, busy, items, extraCount, folded, onSelect, onFold }: BarProps) {
  const frame = useRef<HTMLDivElement>(null)
  const rail = useRef<HTMLDivElement>(null)
  const [overflow, setOverflow] = useState(false)
  const [start, setStart] = useState(true)
  const [end, setEnd] = useState(true)

  function updateEdges() {
    const el = rail.current
    if (!el) return
    setStart(el.scrollLeft <= 1)
    setEnd(el.scrollLeft >= el.scrollWidth - el.clientWidth - 1)
  }

  // Keep the active shortcut on screen without scrolling the material table or the page.
  function revealActive() {
    const el = rail.current!
    const active = Array.from(el.querySelectorAll<HTMLButtonElement>('button[aria-pressed=true]'))
    if (active.length && el.scrollWidth > el.clientWidth) {
      const bounds = el.getBoundingClientRect()
      // A pinned stage and its count under All select the same rows. Keep the one the user chose in view.
      const tab =
        active.find((button) => button === document.activeElement) ??
        active.find((button) => {
          const box = button.getBoundingClientRect()
          return box.left >= bounds.left && box.right <= bounds.right
        }) ??
        active[0]
      const pair = tab.closest('.pin-stages')
      const rect = (pair && pair.clientWidth <= el.clientWidth ? pair : tab).getBoundingClientRect()
      const inset = Math.min(12, Math.max(0, (bounds.width - rect.width) / 2))
      if (rect.left < bounds.left + inset) el.scrollLeft += rect.left - bounds.left - inset
      else if (rect.right > bounds.right - inset) el.scrollLeft += rect.right - bounds.right + inset
    }
    updateEdges()
  }

  useLayoutEffect(() => {
    const host = frame.current!
    const el = rail.current!
    const group = el.firstElementChild!
    const measure = () => {
      setOverflow(group.scrollWidth > host.clientWidth + 1)
      revealActive()
    }
    const observer = new ResizeObserver(measure)
    observer.observe(host)
    observer.observe(el)
    observer.observe(group)
    measure()
    return () => observer.disconnect()
  }, [])

  useLayoutEffect(revealActive, [selected, overflow, folded, extraCount])

  function page(dir: number) {
    const el = rail.current!
    el.scrollBy({
      left: dir * Math.max(80, el.clientWidth * 0.8),
      behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
    })
  }
  const toggle = folded
    ? tr('展开常驻筛选', 'Expand pinned filters')
    : tr('收起常驻筛选', 'Collapse pinned filters')
  return (
    <>
      <div className="filter-pin-frame" ref={frame}>
        {overflow && (
          <button
            type="button"
            className="pin-scroll"
            disabled={start}
            onClick={() => page(-1)}
            aria-label={tr('向左查看更多筛选', 'Scroll filters left')}
          >
            <ChevronLeft size={15} />
          </button>
        )}
        <div
          className="filter-pin-rail"
          ref={rail}
          onScroll={updateEdges}
          data-left={!start || undefined}
          data-right={!end || undefined}
        >
          <MotionGroup className="plan-shortcuts" role="group" aria-label={tr('常用筛选', 'Quick filters')}>
            {items.map(({ key, label, count, progress }) => (
              <Fragment key={key}>
                <button
                  type="button"
                  data-category={key}
                  disabled={busy}
                  aria-pressed={selected === key}
                  onClick={() => onSelect(key === selected ? 'all' : key)}
                >
                  {label}
                  {count !== undefined && <span>{count}</span>}
                </button>
                {progress && (
                  <div className="pin-stages" data-category={key}>
                    <ReviewStageButtons
                      inline
                      category={key}
                      label={label}
                      progress={progress}
                      selected={selected}
                      busy={busy}
                      onSelect={onSelect}
                    />
                  </div>
                )}
              </Fragment>
            ))}
          </MotionGroup>
        </div>
        {overflow && (
          <button
            type="button"
            className="pin-scroll"
            disabled={end}
            onClick={() => page(1)}
            aria-label={tr('向右查看更多筛选', 'Scroll filters right')}
          >
            <ChevronRight size={15} />
          </button>
        )}
      </div>
      {extraCount > 0 && (
        <button
          type="button"
          className="pin-fold"
          aria-label={toggle}
          title={toggle}
          aria-expanded={!folded}
          onClick={onFold}
        >
          {folded ? (
            <>
              <Pin size={13} />+{extraCount}
            </>
          ) : (
            <>
              <ChevronsLeft size={15} />
              {tr('收起', 'Collapse')}
            </>
          )}
        </button>
      )}
    </>
  )
}
