import { useEffect, useId, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api'
import { tr, warehouseName } from '../i18n'
import { periodFigures, type FillSummary } from './fulfillment'
import { fulfillmentError, fulfillmentMessage, fulfillmentPath } from './PartService'
import './material-preview.css'

type Row = { id: string; input: { material_code: string; material_name?: string } }
type Target = { cell: HTMLElement; id: string }
type Cache = Map<string, { data: FillSummary; expires: number }>

function materialCell(target: EventTarget | null) {
  if (!(target instanceof Element) || target.closest('.material-mark')) return null
  return target.closest<HTMLElement>('td.material-code-col,td.material-col')
}

// Delegate to the scroll container so virtual rows and both workspaces share one preview.
export default function MaterialPreview({ container, version, rows }: {
  container: RefObject<HTMLDivElement | null>; version: string; rows: Row[]
}) {
  const [target, setTarget] = useState<Target>()
  const cache = useRef<Cache>(new Map())
  const id = useId()
  const closeTimer = useRef<number | undefined>(undefined)
  const keep = () => window.clearTimeout(closeTimer.current)
  const leave = () => {
    keep()
    closeTimer.current = window.setTimeout(() => setTarget(undefined), 120)
  }
  useEffect(() => {
    const root = container.current
    if (!root) return
    let timer: number | undefined
    const hide = () => {
      window.clearTimeout(timer)
      keep()
      setTarget(undefined)
    }
    const enter = (event: PointerEvent | FocusEvent) => {
      if (event instanceof PointerEvent && (event.pointerType === 'touch' || event.buttons)) return
      if (event instanceof FocusEvent && !(event.target as Element).matches(':focus-visible')) return
      const cell = materialCell(event.target)
      const rowId = cell?.closest<HTMLElement>('[data-material-row]')?.dataset.materialRow
      if (!cell || !rowId || cell === materialCell(event.relatedTarget)) return
      keep()
      window.clearTimeout(timer)
      setTarget(old => old?.id === rowId ? { cell, id: rowId } : undefined)
      const active = event instanceof FocusEvent ? ':focus-within' : ':hover'
      timer = window.setTimeout(() => {
        if (cell.isConnected && cell.matches(active)) setTarget({ cell, id: rowId })
      }, 280)
    }
    const exit = (event: PointerEvent | FocusEvent) => {
      const cell = materialCell(event.target)
      if (!cell || cell === materialCell(event.relatedTarget)) return
      window.clearTimeout(timer)
      leave()
    }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') hide() }
    const events = new AbortController()
    const options = { signal: events.signal }
    root.addEventListener('pointerover', enter, options)
    root.addEventListener('pointerout', exit, options)
    root.addEventListener('focusin', enter, options)
    root.addEventListener('focusout', exit, options)
    window.addEventListener('keydown', escape, options)
    window.addEventListener('pointerdown', hide, options)
    window.addEventListener('pointercancel', hide, options)
    // Scrolling into view can fire just after pointerover or keyboard focus.
    // Dismiss a visible card, but let a pending hover verify its target after the delay.
    window.addEventListener('scroll', () => setTarget(undefined), { ...options, capture: true })
    window.addEventListener('resize', hide, options)
    window.addEventListener('blur', hide, options)
    return () => {
      window.clearTimeout(timer)
      keep()
      events.abort()
    }
  }, [container])

  if (!target || !target.cell.isConnected) return null
  const row = rows.find(item => item.id === target.id)
  if (!row?.input.material_code) return null
  return createPortal(
    <Preview key={row.id + '/' + row.input.material_code} id={id} cell={target.cell}
      row={row} version={version} cache={cache.current} keep={keep} leave={leave} />,
    document.body,
  )
}

function Preview({ id, cell, row, version, cache, keep, leave }: {
  id: string; cell: HTMLElement; row: Row; version: string; cache: Cache; keep: () => void; leave: () => void
}) {
  const panel = useRef<HTMLDivElement>(null)
  const [data, setData] = useState<FillSummary>()
  const [error, setError] = useState('')
  const path = fulfillmentPath(version, row.id) + '?summary=1'
  const code = row.input.material_code

  useEffect(() => {
    const key = path + '/' + code
    const hit = cache.get(key)
    if (hit && hit.expires > Date.now()) {
      setData(hit.data)
      return
    }
    const request = new AbortController()
    api<FillSummary>(path, undefined, 'GET', undefined, request.signal).then(result => {
      if (request.signal.aborted) return
      if (cache.size >= 48) cache.delete(cache.keys().next().value!)
      cache.set(key, { data: result, expires: Date.now() + 30000 })
      setData(result)
    }).catch(reason => {
      if (!request.signal.aborted) setError(fulfillmentError(reason))
    })
    return () => request.abort()
  }, [path, code, cache])

  useLayoutEffect(() => {
    const box = panel.current!
    const trigger = cell.querySelector('button') ?? cell
    trigger.setAttribute('aria-describedby', id)
    // Leave the active row clear for quantity edits and review controls.
    const place = () => {
      const rect = cell.getBoundingClientRect()
      const next = cell.nextElementSibling
      const right = next?.matches('.material-code-col,.material-col')
        ? Math.max(rect.right, next.getBoundingClientRect().right) : rect.right
      const width = Math.min(document.body.clientWidth, document.documentElement.clientWidth)
      box.style.maxWidth = Math.max(0, width - 16) + 'px'
      const w = box.offsetWidth, h = box.offsetHeight
      const maxX = width - w - 8
      const x = right + 8 <= maxX ? right + 8 : Math.min(rect.left, maxX)
      const y = rect.bottom + h + 16 <= window.innerHeight ? rect.bottom + 6 : rect.top - h - 6
      box.style.left = Math.max(8, x) + 'px'
      box.style.top = Math.max(8, Math.min(y, window.innerHeight - h - 8)) + 'px'
    }
    place()
    const observer = new ResizeObserver(place)
    observer.observe(box)
    return () => {
      observer.disconnect()
      trigger.removeAttribute('aria-describedby')
    }
  }, [cell, id])

  return (
    <div ref={panel} id={id} role="tooltip" className="material-preview"
      onPointerEnter={keep} onPointerLeave={leave}>
      <div className="material-preview-heading">
        <strong>{code}</strong>
        <span>{row.input.material_name}</span>
      </div>
      {data ? <Summary data={data} /> : (
        <div role="status">{error ? fulfillmentMessage(error) : tr('正在核对满足率…', 'Checking fill rate…')}</div>
      )}
    </div>
  )
}

function Summary({ data }: { data: FillSummary }) {
  const scope = data.scope === 'stock' ? tr('本仓', 'Local') : tr('合仓', 'Combined')
  return (
    <>
      <div className="material-preview-scope">
        <span>{warehouseName(data.country)} · {scope} · {tr('净备件', 'Net spares')}</span>
        {data.preview && <b>{tr('预览', 'Preview')}</b>}
        <span>{tr('截至 ', 'As of ')}{data.cutoff}</span>
      </div>
      <div className="material-preview-rates">
        <div className="material-preview-labels">
          <span>{tr('区间', 'Period')}</span><span>{tr('满足率', 'Fill rate')}</span>
          <span>{tr('满足 / 总行数', 'Filled / Total')}</span><span>{tr('未满足', 'Missed')}</span>
        </div>
        {([30, 90] as const).map(days => {
          const info = periodFigures(data.periods[days])
          return (
            <div key={days}>
              <span>{tr('近 ' + days + ' 天', days + ' days')}</span>
              {!info.total ? <span className="material-preview-empty">{tr('暂无有效订单', 'No eligible orders')}</span> : <>
                <strong>{info.percent ?? '—'}</strong>
                <span>{info.met} / {info.total}</span>
                <span>{info.missed}</span>
                {!!info.unknown && <small>{info.unknown}{tr(' 行缺少判定，暂不显示比例', ' unclassified lines, rate unavailable')}</small>}
              </>}
            </div>
          )
        })}
      </div>
    </>
  )
}
