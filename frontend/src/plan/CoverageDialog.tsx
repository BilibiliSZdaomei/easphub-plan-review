import { useContext, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { WarehouseCatalog } from '../WarehouseLabel'
import { tr } from '../i18n'
import { Modal } from '../ui'
import { countries, type Coverage } from './coverage'
import './coverage.css'
export default function CoverageDialog({
  warehouse,
  version,
  onClose,
}: {
  warehouse: string
  version: string
  onClose: () => void
}) {
  const market = useContext(WarehouseCatalog)
    .find((w) => w.code === warehouse)
    ?.market?.toUpperCase()
  const country = countries[market || '']
  const [data, setData] = useState<Coverage>(),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false)
  const [present, setPresent] = useState(false)
  const [limit, setLimit] = useState(30)
  const [list, setList] = useState(false)
  const worker = useRef<Worker | null>(null)
  const ctrl = useRef<AbortController | null>(null)
  useEffect(
    () => () => {
      worker.current?.terminate()
      ctrl.current?.abort()
    },
    [],
  )
  async function read(file: File) {
    worker.current?.terminate()
    ctrl.current?.abort()
    const c = new AbortController()
    ctrl.current = c
    setBusy(true)
    setData(undefined)
    setError('')
    setLimit(30)
    setPresent(false)
    setList(false)
    function fail(code = '') {
      setBusy(false)
      setError(
        code === 'conflict'
          ? tr('同一订单记录的判定不同，请使用同一快照的完整明细。', 'Conflicting rows. Choose one snapshot.')
          : tr(
              '无法核对，请检查是否为满足率导出的 UTF-8 明细 CSV。',
              'Check the UTF-8 detail export and try again.',
            ),
      )
    }
    try {
      const { options } = await api<{ options: { label: string }[] }>(
        '/versions/' + version + '/column-options/material_code',
        {},
        'POST',
        undefined,
        c.signal,
      )
      if (c.signal.aborted) return
      const w = new Worker(new URL('./coverage.worker.ts', import.meta.url), { type: 'module' })
      worker.current = w
      w.onmessage = ({ data }) => {
        w.terminate()
        if (c.signal.aborted) return
        if (data.error) fail(data.error)
        else {
          setData(data.result)
          setBusy(false)
        }
      }
      w.onerror = () => {
        w.terminate()
        if (!c.signal.aborted) fail()
      }
      w.postMessage({ file, country, codes: options.map((o) => o.label) })
    } catch {
      if (!c.signal.aborted) fail()
    }
  }
  const rows = data?.items.filter((i) => i.present === present) || []
  return (
    <Modal title={tr('缺件覆盖核对', 'Missed parts vs plan')} onClose={onClose} wide>
      <div className="modal-body coverage-file">
        <strong>
          {market} ·{' '}
          {tr('本版全部料号 × 满足率明细', 'All part numbers in this version × fulfillment details')}
        </strong>
        {country ? (
          <label>
            {tr('选择满足率明细 CSV · 文件仅在本机处理', 'Choose a detail CSV · File stays on this device')}
            <input
              type="file"
              accept="text/csv,.csv"
              disabled={busy}
              onChange={(e) => {
                const f = e.currentTarget.files?.[0]
                e.currentTarget.value = ''
                if (f) void read(f)
              }}
            />
          </label>
        ) : (
          tr('仓库尚未匹配供货市场', 'Unknown supply market')
        )}
        {error && <span role="alert">{error}</span>}
        {busy && <span role="status">{tr('正在核对…', 'Comparing…')}</span>}
        {data && (
          <>
            <div className="coverage-summary">
              <b>
                {tr('已读 ', 'Read ')}
                {data.total}
              </b>
              <b>
                {tr('有效 ', 'Eligible ')}
                {data.eligible}
              </b>
              <b>
                {tr('未满足 ', 'Missed ')}
                {data.misses}
                {tr(' 行', ' lines')}
              </b>
              <b>
                {data.items.length}
                {tr(' 种料号', ' parts')}
              </b>
            </div>
            <small>
              {tr('文件中有效行日期 ', 'Eligible dates in file ')}
              {data.start || '—'} – {data.end || '—'} · {tr('其他市场 ', 'Other markets ')}
              {data.skipped.other} · {tr('范围外 ', 'Excluded ')}
              {data.skipped.excluded} · {tr('判定缺失 ', 'Unknown ')}
              {data.skipped.unknown} · {tr('重复记录 ', 'Duplicates ')}
              {data.skipped.duplicates}
            </small>
            <div className="coverage-tabs">
              {[false, true].map((v) => (
                <button
                  className="secondary compact"
                  aria-pressed={v === present}
                  key={String(v)}
                  onClick={() => {
                    setPresent(v)
                    setLimit(30)
                    setList(false)
                  }}
                >
                  {v ? tr('已在计划', 'In plan') : tr('计划中未找到', 'Not in plan')} ·{' '}
                  {data.items.filter((i) => i.present === v).length}
                </button>
              ))}
              {!!rows.length && (
                <button className="text-button" onClick={() => setList(!list)}>
                  {tr('提取料号', 'Extract codes')}
                </button>
              )}
            </div>
            {list && (
              <textarea
                aria-label={tr('当前料号', 'Current part numbers')}
                readOnly
                rows={4}
                value={rows.map((i) => i.code).join('\n')}
                onFocus={(e) => e.currentTarget.select()}
              />
            )}
            <small>
              {tr(
                '按供货市场的净备件订单行统计。列入计划仅表示料号出现，不代表数量足够或已放行。',
                'Net spare lines in the supply market. A match does not indicate quantity or approval.',
              )}
            </small>
            <div className="coverage-rows">
              <div>
                <b>{tr('物料号', 'Part')}</b>
                <b>{tr('未满足行', 'Missed')}</b>
                <b>{tr('最近未满足', 'Last miss')}</b>
              </div>
              {rows.slice(0, limit).map((i) => (
                <div key={i.code}>
                  <strong>{i.code}</strong>
                  <span>{i.hits}</span>
                  <span>{i.last}</span>
                </div>
              ))}
              {!rows.length && <p>{tr('此组暂无记录', 'No matching lines')}</p>}
              {rows.length > limit && (
                <button className="text-button" onClick={() => setLimit(limit + 50)}>
                  {tr('再看 50 项', 'Show 50 more')}
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </Modal>
  )
}
