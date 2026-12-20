import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Check, Undo2 } from 'lucide-react'
import { formatReviewTime, localDay } from '../api'
import { tr } from '../i18n'
import PageNavigator from '../PageNavigator'
import { isPending, pending, type Entry, type Line, type Report, type Round } from './orderTypes'

type Duplicate = {
  count: number
  matches?: {code: string; match: 'line' | 'quantity'; side: 'sea' | 'air'}[]
  message: string
}
type Props = {
  report: Report
  round: Round
  submit: (data: object, success: string) => Promise<Duplicate | void>
  busy: boolean
  editing: (on: boolean) => void
}
type View = 'open' | 'all' | 'history'
type Edit = 'record' | 'verify' | Entry
type Amounts = { sea: string; air: string }
const size = 40
const canOrder = (r: Line) => isPending(r) || r.state === 'unknown'
const remaining = (r: Line): Amounts => ({ sea: r.left_sea || '0', air: r.left_air || '0' })
const emptyAmount = (v: string) => !/[1-9]/.test(v)
function status(row: Line) {
  switch (row.state) {
    case 'pending':
      return tr('待下单', 'To order')
    case 'partial':
      return tr('部分下单', 'Partial')
    case 'done':
      return tr('已下单', 'Ordered')
    case 'unknown':
      return tr('待核对', 'Check')
    case 'zero':
      return tr('无需下单', 'No order')
    case 'invalid':
      return tr('核准量待核对', 'Check quantity')
  }
}

function Materials({
  rows,
  selected,
  selectable,
  toggle,
  fields,
}: {
  rows: Line[]
  selected?: Set<string>
  selectable?: boolean
  toggle?: (rows: Line[], on: boolean) => void
  fields?: (row: Line) => ReactNode
}) {
  const pageRows = rows.filter(canOrder)
  const checked = pageRows.filter((row) => selected?.has(row.id)).length
  const label = tr('海运 / 空运', 'Sea / Air')
  return (
    <div className="od-scroll">
      <table className="od-table">
        <thead>
          <tr>
            {selectable && (
              <th className="od-checkbox">
                <input
                  type="checkbox"
                  aria-label={tr('全选本页', 'Select page')}
                  disabled={!pageRows.length}
                  checked={checked > 0 && checked === pageRows.length}
                  ref={(el) => {
                    if (el) el.indeterminate = checked > 0 && checked < pageRows.length
                  }}
                  onChange={(e) => toggle?.(pageRows, e.target.checked)}
                />
              </th>
            )}
            <th>{tr('物料号 / 名称', 'Material / Name')}</th>
            <th className="od-mobile">{tr('数量按海运 / 空运显示', 'Quantities shown as sea / air')}</th>
            <th>
              {tr('放行', 'Released')}
              <small>{label}</small>
            </th>
            <th>
              {tr('已下单', 'Ordered')}
              <small>{label}</small>
            </th>
            <th>
              {tr('剩余', 'Remaining')}
              <small>{label}</small>
            </th>
            {fields ? (
              <>
                <th>{tr('ERP 行号','ERP line')}</th>
                <th>{tr('本次海运', 'Sea now')}</th>
                <th>{tr('本次空运', 'Air now')}</th>
              </>
            ) : (
              <th>{tr('状态', 'Status')}</th>
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} data-selected={selected?.has(row.id) || undefined}>
              {selectable && (
                <td className="od-checkbox">
                  <input
                    type="checkbox"
                    aria-label={row.code}
                    disabled={!canOrder(row)}
                    checked={!!selected?.has(row.id)}
                    onChange={(e) => toggle?.([row], e.target.checked)}
                  />
                </td>
              )}
              <td className="od-material">
                <strong>{row.code}</strong> <span>{row.unit}</span>
                <small title={row.name}>{row.name}</small>
                {Number(row.air)>0 && !!row.air_check?.[0] && <small>{tr('可空运','Air allowed')} · {row.air_check.filter(Boolean).join(' · ')}</small>}
              </td>
              <td data-label={tr('放行', 'Released')}>
                {row.sea ?? '—'} <i>/</i> {row.air ?? '—'}
              </td>
              <td data-label={tr('已下单', 'Ordered')}>
                {row.ordered_sea} <i>/</i> {row.ordered_air}
              </td>
              <td data-label={tr('剩余', 'Remaining')} className={isPending(row) ? 'od-accent' : ''}>
                {row.left_sea ?? '—'} <i>/</i> {row.left_air ?? '—'}
              </td>
              {fields ? fields(row) : <td className={'od-state ' + row.state}>{status(row)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function History({ items, reverse }: { items: Entry[]; reverse?: (evt: Entry) => void }) {
  const [limit, setLimit] = useState(20)
  const reversed = new Set(items.map((item) => item.reverses))
  const numbers = new Map(items.map((item) => [item.id, item.seq]))
  if (!items.length)
    return <p className="od-empty">{tr('本版还没有下单记录', 'No order records for this release')}</p>
  return (
    <div className="od-scroll od-history">
      {items.slice(0, limit).map((item) => (
        <article key={item.id}>
          <div className="od-toolbar">
            <strong>
              #{item.seq}{' '}
              {item.kind === 'verify'
                ? tr('历史放行核对', 'Reconciled')
                : item.kind === 'undo'
                  ? tr('撤销登记 #', 'Reversed #') + numbers.get(item.reverses || '')
                  : tr('登记下单', 'Order recorded')}
            </strong>
            {reversed.has(item.id) && <span className="od-warn">{tr('已撤销', 'Reversed')}</span>}
            <small>
              {item.actor} · {formatReviewTime(item.at)}
            </small>
            {reverse && item.kind === 'record' && !reversed.has(item.id) && (
              <button type="button" className="text-button" onClick={() => reverse(item)}>
                <Undo2 size={14} />
                {tr('撤销登记', 'Reverse entry')}
              </button>
            )}
          </div>
          {item.date && (
            <p>
              {tr('下单日期 ', 'Order date ')}
              {item.date}
              {item.reference && ' · ERP ' + item.reference}
            </p>
          )}
          {item.note && <p>{item.note}</p>}
          {!!item.lines.length && <EntryDetails entry={item} />}
        </article>
      ))}
      {limit < items.length && (
        <button className="text-button" onClick={() => setLimit((n) => n + 20)}>
          {tr('加载更多', 'Load more')}
        </button>
      )}
    </div>
  )
}

function EntryDetails({ entry }: { entry: Entry }) {
  const [open, setOpen] = useState(false)
  const [limit, setLimit] = useState(50)
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        {tr('物料明细 ', 'Materials ')} · {entry.lines.length}
        {tr(' 行', ' rows')}
      </summary>
      {open && (
        <>
          {entry.lines.slice(0, limit).map((r) => (
            <div key={r.id} className="od-history-line">
              <b>{r.code}{r.erp_line && ' · #'+r.erp_line}{r.confirmed_split && tr(' · 分批确认',' · Split confirmed')}</b>
              <span>
                {tr('海运 ', 'Sea ')}
                {r.sea} {r.unit}
              </span>
              <span>
                {tr('空运 ', 'Air ')}
                {r.air} {r.unit}
              </span>
            </div>
          ))}
          {limit < entry.lines.length && (
            <button className="text-button" onClick={() => setLimit((n) => n + 50)}>
              {tr('加载更多', 'Load more')}
            </button>
          )}
        </>
      )}
    </details>
  )
}

function Recording({
  rows,
  round,
  submit,
  busy,
  cancel,
}: Pick<Props, 'round' | 'submit' | 'busy'> & {
  rows: Line[]
  cancel: () => void
}) {
  const [erp, setErp] = useState<Record<string, string>>({})
  const [duplicate, setDuplicate] = useState<Duplicate>()
  const referenceInput = useRef<HTMLInputElement>(null)
  const noteInput = useRef<HTMLInputElement>(null)
  const firstMatch = duplicate?.matches?.[0]
  useEffect(() => {
    if (duplicate) noteInput.current?.focus()
  }, [duplicate])
  function resetCheck() {
    setError('')
    setDuplicate(undefined)
  }
  const [values, setValues] = useState<Map<string, Amounts>>(() => new Map())
  const [date, setDate] = useState(() => localDay(new Date().toISOString()))
  const [ref, setRef] = useState('')
  const [note, setNote] = useState('')
  const [page, setPage] = useState(1)
  const [error, setError] = useState('')
  const amount = (r: Line) => values.get(r.id) ?? remaining(r)
  function field(row: Line, method: keyof Amounts) {
    const current = amount(row)
    const max = remaining(row)[method]
    const label = row.code + ' ' + (method === 'sea' ? tr('本次海运', 'Sea now') : tr('本次空运', 'Air now'))
    return (
      <td
        className="od-field"
        data-label={method === 'sea' ? tr('本次海运', 'Sea now') : tr('本次空运', 'Air now')}
      >
        <input
          aria-label={label}
          inputMode="decimal"
          maxLength={26}
          autoComplete="off"
          disabled={busy || emptyAmount(max)}
          value={current[method]}
          onChange={(e) => {
            const next = { ...current, [method]: e.target.value.trim() }
            setValues((prev) => new Map(prev).set(row.id, next))
            resetCheck()
          }}
        />
      </td>
    )
  }
  async function save() {
    if (busy || (duplicate && !note.trim())) return
    if (!ref.trim() && Object.values(erp).some(value => value.trim())) {
      setError(tr('已填 ERP 行号，请补充单号或清空行号。', 'Enter the ERP order number or clear the line number.'))
      referenceInput.current?.focus()
      return
    }
    const lines = []
    for (const [index, r] of rows.entries()) {
      const pair = amount(r)
      const valid = (v: string, max: string) =>
        /^[0-9]{1,13}([.][0-9]{1,12})?$/.test(v) && Number(v) <= Number(max)
      if (
        !valid(pair.sea, r.left_sea!) ||
        !valid(pair.air, r.left_air!) ||
        (emptyAmount(pair.sea) && emptyAmount(pair.air))
      ) {
        setError(
          r.code +
            tr(
              ' 的数量有误。请按海运和空运分别填写，不能超过剩余量或同时为零。',
              ' — enter non-negative amounts within the remaining quantities, with at least one above zero.',
            ),
        )
        setPage(Math.floor(index / size) + 1)
        return
      }
      lines.push({ id: r.id, ...pair, erp_line:erp[r.id]?.trim()||'' })
    }
    const conflict = await submit(
      {
        kind: 'record',
        ...(duplicate ? { confirm_duplicate: true } : {}),
        order_date: date,
        offset_minutes: -new Date().getTimezoneOffset(),
        reference: ref.trim(),
        note: note.trim(),
        lines,
      },
      tr('已登记 ', 'Recorded ') + rows.length + tr(' 行，可在下单记录中查看。', ' rows. See order history.'),
    )
    if (conflict) {
      const index = rows.findIndex(row => row.code === conflict.matches?.[0]?.code)
      if (index >= 0) setPage(Math.floor(index / size) + 1)
      setDuplicate(conflict)
    }
  }
  return (
    <>
      {duplicate ? (
        <div className="od-info od-duplicate" role="alert">
          <strong>{tr('疑似重复登记', 'Possible duplicate')} · {duplicate.count} {tr('行', 'lines')}</strong>
          <span>{firstMatch ? <>
            {firstMatch.code} · {firstMatch.side === 'sea' ? tr('海运', 'Sea') : tr('空运', 'Air')} · {
              firstMatch.match === 'line' ? tr('相同单号和行号已有登记。', 'The order and line already have a record.')
                : ref.trim() ? tr('相同单号已登记过同样数量。', 'Same order and quantity already recorded.')
                : tr('本版当天已登记过相同数量且均未填单号。', 'Same date and quantity with no order number.')}
            {(duplicate.matches?.length ?? 0) > 1 && ' ' + duplicate.matches!.slice(1).map(m => m.code).join('、')}
            {duplicate.count > 5 && ' …'}
          </> : duplicate.message} {tr('请核对录入内容。确为分批时，填写备注后确认。', 'Check the entry. For a split, add a note and confirm.')}</span>
        </div>
      ) : <p className="od-info">
        {tr(
          '默认填入所选行的全部剩余量。请按 ERP 实际下单量修改，未下单的运输方式填 0。',
          'Defaults are the full balances. Enter actual ERP quantities. Use 0 for a transport mode not ordered.',
        )}
      </p>}
      <div className="od-fields">
        <label>
          {tr('下单日期', 'Order date')}
          <input
            type="date"
            disabled={busy}
            required
            value={date}
            min={round.at ? localDay(round.at) : undefined}
            max={localDay(new Date().toISOString())}
            onChange={(e) => { setDate(e.target.value); resetCheck() }}
          />
        </label>
        <label>
          {tr('ERP 单号', 'ERP order no.')}
          <input
            disabled={busy}
            ref={referenceInput}
            value={ref}
            maxLength={100}
            onChange={(e) => { setRef(e.target.value); resetCheck() }}
            placeholder={tr('选填', 'Optional')}
          />
        </label>
        <label>
          {duplicate ? tr('分批备注（必填）', 'Split note (required)') : tr('备注', 'Note')}
          <input
            ref={noteInput}
            required={!!duplicate}
            disabled={busy}
            value={note}
            maxLength={200}
            onChange={(e) => setNote(e.target.value)}
            placeholder={duplicate ? tr('填写分批原因', 'Reason for split') : tr('选填', 'Optional')}
          />
        </label>
      </div>
      {error && (
        <p className="od-error" role="alert">
          {error}
        </p>
      )}
      <Materials
        key={page}
        rows={rows.slice((page - 1) * size, page * size)}
        fields={(r) => (
          <>
            <td className="od-field" data-label={tr('ERP 行号','ERP line')}>
              <input aria-label={r.code+tr(' ERP 行号', ' ERP line')} value={erp[r.id]||''} maxLength={50} disabled={busy}
                placeholder={tr('选填','Optional')} onChange={e=>{setErp({...erp,[r.id]:e.target.value});resetCheck()}}/>
            </td>
            {field(r, 'sea')}
            {field(r, 'air')}
          </>
        )}
      />
      <div className="od-footer">
        {rows.length > size && (
          <PageNavigator page={page} pages={Math.ceil(rows.length / size)} disabled={busy} onPage={setPage} />
        )}
        <div className="od-links">
          <button className="secondary compact" disabled={busy} onClick={cancel}>
            {tr('返回选择', 'Back to selection')}
          </button>
          <button
            className="primary compact"
            disabled={
              busy ||
              (!!duplicate && !note.trim()) ||
              !date ||
              date > localDay(new Date().toISOString()) ||
              (!!round.at && date < localDay(round.at))
            }
            onClick={save}
          >
            <Check size={15} />
            {duplicate ? tr('确认分批登记 ', 'Confirm split for ') : tr('确认登记 ', 'Record ')}
            {rows.length}
            {tr(' 行', ' rows')}
          </button>
        </div>
      </div>
    </>
  )
}

function Confirm({
  edit,
  round,
  submit,
  busy,
  cancel,
}: Pick<Props, 'round' | 'submit' | 'busy'> & {
  edit: 'verify' | Entry
  cancel: () => void
}) {
  const [note, setNote] = useState('')
  const verify = edit === 'verify'
  function confirm() {
    if (verify)
      void submit(
        { kind: 'verify', confirm_remaining: true },
        tr('已核对本版历史放行。', 'Release reconciled.'),
      )
    else
      void submit(
        { kind: 'undo', record_id: edit.id, note: note.trim() },
        tr('已撤销本次登记，原记录已保留。', 'Entry reversed. The original remains in history.'),
      )
  }
  return (
    <div className="od-confirm">
      {verify ? (
        <>
          <strong>
            {tr('确认已补齐 V', 'Confirm all prior ERP orders for V')}
            {round.seq}
            {tr(' 的下单记录？', ' are recorded?')}
          </strong>
          <p>
            {tr('核对后，剩余 ', 'After confirmation, the remaining ')}
            {round.unknown}
            {tr(
              ' 行的未登记量将进入待下单清单。此核对只需进行一次。',
              ' unrecorded lines will be available to order. This step is final.',
            )}
          </p>
        </>
      ) : (
        <>
          <strong>
            {tr('撤销整笔登记 #', 'Reverse entry #')}
            {edit.seq} · {edit.lines.length}
            {tr(' 行', ' rows')}
            {edit.reference && ' · ' + edit.reference}
          </strong>
          <p>
            {tr(
              '只撤销平台登记，恢复本笔数量。ERP 订单不会被取消。',
              'Reverses this entire entry and restores its quantities. The ERP order stays active.',
            )}
          </p>
          <label>
            {tr('撤销原因', 'Reason for reversal')}
            <input
              required
              autoFocus
              value={note}
              disabled={busy}
              maxLength={200}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
        </>
      )}
      <div className="od-footer">
        <div className="od-links">
          <button className="secondary compact" disabled={busy} onClick={cancel}>
            {tr('取消', 'Cancel')}
          </button>
          <button className="primary compact" disabled={busy || (!verify && !note.trim())} onClick={confirm}>
            {verify ? tr('确认核对完成', 'Confirm reconciliation') : tr('确认撤销', 'Confirm reversal')}
          </button>
        </div>
      </div>
    </div>
  )
}

export default function OrderRows({ report, round, submit, busy, editing }: Props) {
  const count = round.verified ? pending(round) : round.unknown
  const [view, setView] = useState<View>(
    count ? 'open' : round.done && report.history.length ? 'history' : 'all',
  )
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<Set<string>>(() => new Set())
  const [edit, setEdit] = useState<Edit | null>(null)
  const matching = useMemo(() => {
    const text = query.trim().toLowerCase()
    return report.rows.filter(
      (r) =>
        (view !== 'open' || canOrder(r)) && (!text || (r.code + ' ' + r.name).toLowerCase().includes(text)),
    )
  }, [report.rows, query, view])
  const available = matching.filter(canOrder)
  const pages = Math.ceil(matching.length / size)
  function toggle(lines: Line[], on: boolean) {
    setSelected((prev) => {
      const next = new Set(prev)
      for (const row of lines) {
        if (on) next.add(row.id)
        else next.delete(row.id)
      }
      return next
    })
  }
  function change(action: Edit | null) {
    setEdit(action)
    editing(!!action)
  }
  const props = { round, submit, busy, cancel: () => change(null) }
  if (edit === 'record')
    return <Recording {...props} rows={report.rows.filter((row) => selected.has(row.id))} />
  if (edit) return <Confirm {...props} edit={edit} />
  return (
    <>
      {!round.verified && (
        <div className="od-info od-legacy">
          <span>
            {tr(
              '历史放行尚未核对。请先补登记已有 ERP 订单，核对后才能导出剩余量。',
              'Historical release. Record existing ERP orders first. Reconcile before exporting the balance.',
            )}
          </span>
          {report.can_edit && (
            <button className="text-button" disabled={selected.size > 0} onClick={() => change('verify')}>
              {tr('核对剩余量', 'Reconcile balance')}
            </button>
          )}
        </div>
      )}
      {round.invalid > 0 && (
        <p className="od-warn">
          {round.invalid}
          {tr(
            ' 行核准量异常，已排除。请在全部放行中查看。',
            ' invalid lines excluded. See all released lines.',
          )}
        </p>
      )}
      <div className="od-toolbar">
        <div className="od-tabs">
          {(
            [
              ['open', round.verified ? tr('待下单', 'To order') : tr('待核对', 'Check'), count],
              ['all', tr('全部放行', 'All released'), round.total],
              ['history', tr('下单记录', 'Order history'), report.history.length],
            ] as const
          ).map(([v, label, total]) => (
            <button
              key={v}
              aria-pressed={v === view}
              onClick={() => {
                setPage(1)
                setView(v)
                setQuery('')
                setSelected(new Set())
              }}
            >
              {label} <b>{total}</b>
            </button>
          ))}
        </div>
        {view !== 'history' && (
          <input
            type="search"
            value={query}
            aria-label={tr('查找放行物料', 'Find released materials')}
            placeholder={tr('物料号或名称', 'Material number or name')}
            onChange={(e) => {
              setQuery(e.target.value)
              setPage(1)
              setSelected(new Set())
            }}
          />
        )}
      </div>
      {view === 'history' ? (
        <History items={report.history} reverse={report.can_edit ? change : undefined} />
      ) : (
        <>
          {matching.length ? (
            <Materials
              key={page + view + query}
              rows={matching.slice((page - 1) * size, page * size)}
              selectable={report.can_edit && available.length > 0}
              selected={selected}
              toggle={toggle}
            />
          ) : (
            <p className="od-empty">
              {query
                ? tr('没有匹配的物料', 'No matching materials')
                : tr('本版没有待处理的物料', 'No outstanding lines in this release')}
            </p>
          )}
          <div className="od-footer">
            {report.can_edit && !!available.length && (
              <>
                <button
                  className="text-button"
                  disabled={available.length > 10000}
                  onClick={() => toggle(available, true)}
                >
                  {tr('全选可登记行', 'Select eligible')} ({available.length})
                </button>
                {selected.size > 0 && (
                  <button className="text-button" onClick={() => setSelected(new Set())}>
                    {tr('清空选择', 'Clear')}
                  </button>
                )}
              </>
            )}
            {pages > 1 && <PageNavigator page={page} pages={pages} disabled={busy} onPage={setPage} />}
            {report.can_edit && !!available.length && (
              <div className="od-links">
                {selected.size > 10000 && tr('每次最多 10,000 行', 'Up to 10,000 rows at once')}
                <button
                  className="primary compact"
                  disabled={!selected.size || selected.size > 10000}
                  onClick={() => change('record')}
                >
                  {round.verified
                    ? tr('登记已下单', 'Record order')
                    : tr('补登记已下单', 'Record prior order')}
                  {!!selected.size && ' (' + selected.size + ')'}
                </button>
              </div>
            )}
          </div>
        </>
      )}
    </>
  )
}
