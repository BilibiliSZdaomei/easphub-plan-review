import { useState } from 'react'
import { RotateCcw } from 'lucide-react'
import { Modal } from '../ui'
import { tr } from '../i18n'
import './change-receipt.css'
type Row = { id: string; input: Record<string, string | number> }
type Edits = Record<string, Record<string, string>>
export default function ChangeReceipt({
  edits,
  rows,
  revert,
  busy,
}: {
  edits: Edits
  rows: Row[]
  revert: (id: string, key: string, val: string) => void
  busy: boolean
}) {
  const [open, setOpen] = useState(false)
  const index = new Map(open ? rows.filter(Boolean).map((r) => [r.id, r.input] as const) : [])
  const changes = Object.entries(edits).flatMap(([id, patch]) =>
    Object.entries(patch).map(([field, value]) => ({ id, field, value, row: index.get(id) })),
  )
  const title = tr('核对修改', 'Review changes')
  return (
    <>
      <button disabled={busy} className="text-button" onClick={() => setOpen(true)}>
        {title} · {Object.keys(edits).length}
        {tr(' 行', ' rows')}
      </button>
      {open && (
        <Modal title={title} onClose={() => setOpen(false)}>
          <div className="modal-body change-receipt">
            <small>
              {tr('原值 → 当前输入 · 点撤销可单独还原这一格', 'Saved → Draft · Undo a single cell')}
            </small>
            {changes.map(({ id, field, value, row }) => {
              const old = String(row?.[field] ?? '')
              const mode = field === 'air_plan_qty' ? tr('空运', 'Air') : tr('海运', 'Sea')
              const code = String(row?.material_code || tr('待加载', 'Not loaded'))
              return (
                <div key={id + field} className="receipt-change">
                  <span>
                    <strong>{code}</strong>
                    <small>
                      {mode} · {row?.material_name}
                    </small>
                  </span>
                  <span>
                    {old || '—'} → <b>{value || tr('空白', 'Blank')}</b>
                  </span>
                  <button
                    className="icon-button"
                    disabled={busy || !row}
                    aria-label={tr('还原 ', 'Undo ') + code + ' ' + mode}
                    onClick={() => revert(id, field, old)}
                  >
                    <RotateCcw size={16} />
                  </button>
                </div>
              )
            })}
            <div className="modal-actions">
              <button className="secondary" onClick={() => setOpen(false)}>
                {tr('回到表格', 'Back to table')}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </>
  )
}
