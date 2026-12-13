import { CalendarDays, ChevronDown, ChevronLeft, ChevronRight, Minus } from 'lucide-react'
import { useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { localDay } from '../api'
import { systemText, tr, useLanguage } from '../i18n'
import { ToolMenu } from '../plan/ToolMenu'
import { betweenDates, monthDays, recentRanges, shiftDay, shiftMonth, type Interval } from './calendar'

type Props = Interval & { onApply: (dates: Interval) => void }

function caption({ fromDay, toDay }: Interval) {
  const short = (day: string) => day.replaceAll('-', '/')
  if (fromDay && toDay) {
    if (fromDay === toDay) return short(fromDay)
    const end = fromDay.slice(0, 4) === toDay.slice(0, 4) ? toDay.slice(5) : toDay
    return short(fromDay) + ' – ' + short(end)
  }
  if (fromDay) return tr('自 ', 'From ') + short(fromDay)
  if (toDay) return tr('截至 ', 'Through ') + short(toDay)
  return systemText('更新日期')
}

export default function UpdateDates({ fromDay, toDay, onApply }: Props) {
  const active = !!(fromDay || toDay)
  const text = caption({ fromDay, toDay })
  return (
    <ToolMenu
      kind="dates"
      label={systemText('更新日期')}
      active={active}
      description={active ? text : undefined}
      trigger={
        <>
          <CalendarDays size={16} />
          <span>{text}</span>
          <ChevronDown size={14} />
        </>
      }
    >
      {(close) => (
        <DatePanel
          onCancel={close}
          fromDay={fromDay}
          toDay={toDay}
          onApply={(next) => {
            onApply(next)
            close()
          }}
        />
      )}
    </ToolMenu>
  )
}

function DatePanel({ fromDay, toDay, onApply, onCancel }: Props & { onCancel: () => void }) {
  const language = useLanguage()
  const [today] = useState(() => localDay(new Date().toISOString()))
  const [draft, setDraft] = useState({ fromDay, toDay })
  const [cursor, setCursor] = useState(fromDay || toDay || today)
  const [start, setStart] = useState(fromDay && toDay ? '' : fromDay || toDay)
  const [hover, setHover] = useState('')
  const grid = useRef<HTMLDivElement>(null)
  const focusDay = useRef(false)
  const preset = useMemo(() => recentRanges(today), [today])
  const shortcuts = [
    [tr('今天', 'Today'), preset.today],
    [tr('近7天', '7 days'), preset.week],
    [tr('近30天', '30 days'), preset.recent],
    [tr('本月', 'This month'), preset.month],
    [tr('上月', 'Last month'), preset.previous],
  ] as const
  const month = cursor.slice(0, 7)
  const days = useMemo(() => monthDays(month + '-01'), [month])
  const title = useMemo(
    () =>
      new Intl.DateTimeFormat(language, {
        month: 'long',
        year: 'numeric',
        timeZone: 'UTC',
      }).format(new Date(month + '-01T00:00:00Z')),
    [month, language],
  )
  const selected = shortcuts.find(
    ([, range]) => range.fromDay === draft.fromDay && range.toDay === draft.toDay,
  )
  const range = start && hover ? betweenDates(start, hover) : draft
  const reversed = !!draft.toDay && draft.fromDay > draft.toDay

  useLayoutEffect(() => {
    if (!focusDay.current) return
    focusDay.current = false
    grid.current?.querySelector<HTMLButtonElement>('button[tabindex="0"]')?.focus({ preventScroll: true })
  }, [cursor])

  function pick(day: string) {
    setCursor(day)
    setHover('')
    setDraft(start ? betweenDates(start, day) : { fromDay: day, toDay: '' })
    setStart(start ? '' : day)
  }

  function navigate(event: KeyboardEvent<HTMLButtonElement>, day: string, index: number) {
    const byDay: Record<string, number> = {
      ArrowLeft: -1,
      ArrowRight: 1,
      ArrowUp: -7,
      ArrowDown: 7,
      Home: -(index % 7),
      End: 6 - (index % 7),
    }
    const next =
      event.key === 'PageDown'
        ? shiftMonth(day, 1)
        : event.key === 'PageUp'
          ? shiftMonth(day, -1)
          : event.key in byDay
            ? shiftDay(day, byDay[event.key])
            : null
    if (!next) return
    event.preventDefault()
    if (next === day) return
    focusDay.current = true
    setCursor(next)
    if (start) setHover(next)
  }

  function typeDate(key: keyof Interval, value: string) {
    const next = { ...draft, [key]: value }
    setStart(next.fromDay && next.toDay ? '' : next.fromDay || next.toDay)
    setHover('')
    setDraft(next)
    if (value && value.length === 10) setCursor(value)
  }
  return (
    <form
      className="date-picker"
      onSubmit={(event) => {
        event.preventDefault()
        if (!reversed) onApply(draft)
      }}
    >
      <div className="date-shortcuts">
        {shortcuts.map(([label, dates]) => (
          <button
            type="button"
            key={label}
            title={caption(dates)}
            aria-pressed={dates === selected?.[1]}
            onClick={() => onApply(dates)}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="date-month">
        <button
          type="button"
          aria-label={tr('上个月', 'Previous month')}
          onClick={() => setCursor(shiftMonth(cursor, -1))}
        >
          <ChevronLeft size={16} />
        </button>
        <strong aria-live="polite">{title}</strong>
        <button
          type="button"
          aria-label={tr('下个月', 'Next month')}
          onClick={() => setCursor(shiftMonth(cursor, 1))}
        >
          <ChevronRight size={16} />
        </button>
      </div>
      <div className="date-grid" ref={grid} role="group" aria-label={title} onMouseLeave={() => setHover('')}>
        {(language === 'en' ? ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'] : [...'一二三四五六日']).map(
          (label) => (
            <span aria-hidden="true" key={label}>
              {label}
            </span>
          ),
        )}
        {days.map((day, index) => {
          if (!day) return <span key={index} />
          const edge = day === range.fromDay || day === range.toDay
          const inside = !!range.toDay && !!range.fromDay && day >= range.fromDay && day <= range.toDay
          return (
            <button
              type="button"
              key={day}
              tabIndex={day === cursor ? 0 : -1}
              aria-label={day}
              aria-current={day === today ? 'date' : undefined}
              aria-pressed={day === draft.fromDay || day === draft.toDay}
              data-outside={!day.startsWith(month) || undefined}
              data-edge={edge || undefined}
              data-range={inside || undefined}
              data-first={(inside && day === range.fromDay) || undefined}
              data-last={(inside && day === range.toDay) || undefined}
              onMouseEnter={() => {
                if (start) setHover(day)
              }}
              onKeyDown={(event) => navigate(event, day, index)}
              onClick={() => pick(day)}
            >
              <span>{Number(day.slice(-2))}</span>
            </button>
          )
        })}
      </div>
      <div className="date-fields">
        <input
          aria-label={systemText('开始日期')}
          type="date"
          min="0001-01-01"
          max="9999-12-31"
          value={draft.fromDay}
          onChange={(e) => typeDate('fromDay', e.target.value)}
        />
        <Minus size={12} />
        <input
          aria-label={systemText('结束日期')}
          type="date"
          min="0001-01-01"
          max="9999-12-31"
          value={draft.toDay}
          onChange={(e) => typeDate('toDay', e.target.value)}
        />
      </div>
      {reversed && (
        <div className="date-error" role="alert">
          {tr('结束日期不能早于开始日期', 'End date must be on or after the start date')}
        </div>
      )}
      <div className="date-commands">
        <button type="button" className="text-button" onClick={() => onApply({ fromDay: '', toDay: '' })}>
          {tr('不限日期', 'Any date')}
        </button>
        <button type="button" className="secondary compact" onClick={onCancel}>
          {tr('取消', 'Cancel')}
        </button>
        <button type="submit" className="primary compact" disabled={reversed}>
          {tr('应用', 'Apply')}
        </button>
      </div>
    </form>
  )
}
