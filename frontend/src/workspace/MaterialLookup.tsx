import { useState, useRef, useEffect } from 'react'
import { ScanSearch, ArrowUpRight } from 'lucide-react'
import { Modal } from '../ui'
import { tr } from '../i18n'
import { api, planStateLabel } from '../api'
import type { BatchSummary } from './types'
import './lookup.css'

type Match = { version: string; code: string; sea: string; air: string; count: number }
export default function MaterialLookup({
  rows,
  show,
}: {
  rows: BatchSummary[]
  show: (row: BatchSummary, code: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<Match[]>([])
  const [range, setRange] = useState<BatchSummary[]>([])
  const [scanned, setScanned] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])
  function clear() {
    active.current?.abort()
    setResults([])
    setRange([])
    setScanned(0)
    setBusy(false)
    setError('')
  }
  async function run(more = false) {
    if (!query.trim() || busy) return
    const list = more ? range : [...rows].sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    if (!more) {
      clear()
      setRange(list)
    }
    const request = new AbortController()
    active.current = request
    setBusy(true)
    setError('')
    const start = more ? scanned : 0
    const targets = list.slice(start, start + 12)
    try {
      const matches = await api<Match[]>(
        '/material-lookup',
        { code: query.trim(), versions: targets.map((b) => b.current_id) },
        'POST',
        undefined,
        request.signal,
      )
      if (request.signal.aborted) return
      setResults((prev) => (more ? [...prev, ...matches] : matches))
      setScanned(start + targets.length)
    } catch (e) {
      if (!request.signal.aborted) setError((e as Error).message)
    } finally {
      if (!request.signal.aborted) setBusy(false)
    }
  }
  const title = tr('按料号找计划', 'Find by part')
  return (
    <>
      <button
        className="text-button"
        title={title}
        onClick={() => {
          clear()
          setOpen(true)
        }}
      >
        <ScanSearch size={16} />
        {title}
      </button>
      {open && (
        <Modal
          title={title}
          onClose={() => {
            clear()
            setOpen(false)
          }}
        >
          <div className="modal-body lookup-plans">
            <small>
              {tr(
                '在当前列表的最新版中精确匹配，按最近更新分组查找。',
                'Exact match across current versions, newest first.',
              )}
            </small>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                void run()
              }}
            >
              <input
                aria-label={tr('物料号', 'Part number')}
                autoFocus
                maxLength={160}
                placeholder={tr('输入完整物料号', 'Enter a full part number')}
                value={query}
                onChange={(e) => {
                  clear()
                  setQuery(e.target.value)
                }}
              />
              <button className="primary" disabled={busy || !query.trim() || !rows.length}>
                {tr('查找', 'Search')}
              </button>
            </form>
            <div role="status">
              {busy
                ? tr('查找中…', 'Searching…')
                : error ||
                  (!scanned
                    ? tr('可查 ', 'Available ') + rows.length
                    : tr('已查 ', 'Checked ') +
                      scanned +
                      ' / ' +
                      range.length +
                      ' · ' +
                      tr('命中 ', 'Matches ') +
                      results.length)}
            </div>
            {results.map((m) => {
              const b = range.find((row) => row.current_id === m.version)!
              return (
                <button className="lookup-match" key={m.version} onClick={() => show(b, m.code)}>
                  <span>
                    <strong>{b.title}</strong>
                    <small>
                      {b.number} · V{b.version} · {planStateLabel(b.state)}
                    </small>
                  </span>
                  <span>
                    {m.count === 1
                      ? tr('海运 ', 'Sea ') + m.sea + ' / ' + tr('空运 ', 'Air ') + m.air
                      : m.count + tr(' 行', ' rows')}
                  </span>
                  <ArrowUpRight size={16} />
                </button>
              )
            })}
            {!busy && scanned > 0 && !results.length && (
              <p>{tr('已查范围内没有该料号', 'No match in the checked plans')}</p>
            )}
            {scanned > 0 && scanned < range.length && (
              <button className="secondary" disabled={busy} onClick={() => run(true)}>
                {tr('继续查找', 'Check more')} · {Math.min(12, range.length - scanned)}
              </button>
            )}
          </div>
        </Modal>
      )}
    </>
  )
}
