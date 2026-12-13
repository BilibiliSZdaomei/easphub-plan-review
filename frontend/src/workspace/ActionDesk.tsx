import { useState } from 'react'
import { ArrowUpRight, ListChecks } from 'lucide-react'
import type { BatchSummary } from './types'
import { natural } from '../Workflow'
import { tr, warehouseName } from '../i18n'
import { Modal } from '../ui'
import './action-desk.css'

type Test = (b: BatchSummary) => boolean
export default function ActionDesk({
  rows,
  review,
  edit,
  final,
  open,
}: {
  rows: BatchSummary[]
  review: Test
  edit: Test
  final: Test
  open: (id: string) => void
}) {
  const [show, setShow] = useState(false)
  const [stage, setStage] = useState('all')
  const [bySize, setBySize] = useState(false)
  const items = rows
    .filter((b) => review(b) || edit(b))
    .map((b) => {
      const remaining = Math.max(0, b.summary.total - b.summary.reviewed)
      const key = edit(b)
        ? b.state === 'RETURNED'
          ? 'fix'
          : 'draft'
        : final(b)
          ? 'finish'
          : b.reviewer_id
            ? 'working'
            : 'claim'
      return { b, key, left: edit(b) ? b.summary.total : remaining, time: b.stage_seconds }
    })
  const labels: Record<string, string> = {
    all: tr('全部', 'All'),
    fix: tr('改退回', 'Revise'),
    draft: tr('编制中', 'Draft'),
    claim: tr('待领取', 'Claim'),
    working: tr('继续复审', 'Resume'),
    finish: tr('待终审', 'Finalize'),
  }
  if (!items.length) return null
  const listing = items
    .filter((i) => stage === 'all' || i.key === stage)
    .sort((a, b) => (bySize ? a.left - b.left : (b.time ?? -1) - (a.time ?? -1)))
  const caption = tr('办理顺序', 'Work queue')
  return (
    <>
      <button
        className="secondary compact"
        onClick={() => {
          setStage('all')
          setShow(true)
        }}
      >
        <ListChecks size={16} />
        {caption}
      </button>
      {show && (
        <Modal wide title={caption} onClose={() => setShow(false)}>
          <div className="modal-body action-desk">
            <div className="desk-toggles">
              {Object.entries(labels).map(([key, label]) => {
                const count = key === 'all' ? items.length : items.filter((i) => i.key === key).length
                return count > 0 || key === stage ? (
                  <button key={key} aria-pressed={key === stage} onClick={() => setStage(key)}>
                    {label} <b>{count}</b>
                  </button>
                ) : null
              })}
            </div>
            <div className="desk-filter">
              <small>{tr('当前筛选内 · 仅本人可办理', 'Current filters · Actionable by you')}</small>
              <select
                aria-label={tr('办理排序', 'Work order')}
                value={bySize ? 'rows' : 'time'}
                onChange={(e) => setBySize(e.target.value === 'rows')}
              >
                <option value="time">{tr('环节最久优先', 'Longest in stage first')}</option>
                <option value="rows">{tr('行数少的优先', 'Fewest rows first')}</option>
              </select>
            </div>
            <div>
              {listing.map(({ b, key, left, time }) => (
                <button className="desk-row" key={b.id} onClick={() => open(b.id)}>
                  <span>
                    <strong>{b.title}</strong>
                    <small>
                      {warehouseName(b.warehouse_name)} · {b.number}
                    </small>
                  </span>
                  <span>
                    {labels[key]}
                    <small>{natural(time)}</small>
                  </span>
                  <span>
                    {edit(b) ? tr('共 ', 'Total ') : tr('待审 ', 'Pending ')}
                    {left}
                    {!edit(b) && <progress max={Math.max(b.summary.total, 1)} value={b.summary.reviewed} />}
                  </span>
                  <ArrowUpRight size={17} />
                </button>
              ))}
            </div>
          </div>
        </Modal>
      )}
    </>
  )
}
