import { useState, useEffect } from 'react'
import { tr } from '../i18n'
import { api } from '../api'
import { Modal } from '../ui'
import './selection-sheet.css'
type Line = {
  id: string
  input: { material_code: string; material_name: string; sea_plan_qty: string; air_plan_qty: string }
}
function cell(v: unknown) {
  const text = String(v ?? '').replace(/[\t\r\n]+/g, ' ')
  return /^\s*[=+@-]/.test(text) ? "'" + text : text
}
export default function SelectionSheet({
  selection,
  version,
  revision,
  busy,
  proceed,
}: {
  selection: Set<string>
  version: string
  revision: number
  busy: boolean
  proceed: (next: () => void) => void
}) {
  const [show, setShow] = useState(false)
  return (
    <>
      <button type="button" disabled={busy || !selection.size} onClick={() => proceed(() => setShow(true))}>
        {tr('复制所选', 'Copy rows')}
      </button>
      {show && (
        <Sheet
          key={version + revision}
          ids={[...selection]}
          version={version}
          revision={revision}
          close={() => setShow(false)}
        />
      )}
    </>
  )
}
function Sheet({
  ids,
  version,
  revision,
  close,
}: {
  ids: string[]
  version: string
  revision: number
  close: () => void
}) {
  const [keysOnly, setKeys] = useState(false),
    [result, setResult] = useState<Line[] | null>(null)
  const [message, setMessage] = useState(''),
    [loaded, setLoaded] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      const rows: Line[] = []
      for (let i = 0; i < ids.length; i += 64) {
        const part = ids.slice(i, i + 64)
        const data = await api<{ revision: number; items: Line[] }>(
          '/versions/' + version + '/table-rows',
          { ids: part, revision },
          'POST',
          undefined,
          controller.signal,
        )
        if (controller.signal.aborted) return
        if (
          data.revision !== revision ||
          part.length !== data.items.length ||
          !part.every((v, j) => data.items[j].id === v)
        )
          throw Error()
        rows.push(...data.items)
        setLoaded(rows.length)
      }
      setResult(rows)
    }
    void load().catch(() => {
      if (!controller.signal.aborted)
        setMessage(tr('所选行有变化，请重新核对。', 'Selected rows changed. Check again.'))
    })
    return () => controller.abort()
  }, [])
  const lines =
    result?.map(({ input: i }) =>
      keysOnly ? [i.material_code] : [i.material_code, i.material_name, i.sea_plan_qty, i.air_plan_qty],
    ) ?? []
  const header = [tr('物料号', 'Part number'), tr('名称', 'Name'), tr('海运', 'Sea'), tr('空运', 'Air')]
  const text = (keysOnly ? lines : [header, ...lines]).map((r) => r.map(cell).join('\t')).join('\r\n')
  return (
    <Modal title={tr('复制所选', 'Copy rows') + ' · ' + ids.length} onClose={close}>
      <div className="modal-body selection-sheet">
        {!result ? (
          <span role="status">{message || tr('核对中 ', 'Checking ') + loaded + ' / ' + ids.length}</span>
        ) : (
          <>
            <div>
              {[false, true].map((v) => (
                <button
                  className="secondary compact"
                  key={String(v)}
                  aria-pressed={keysOnly === v}
                  onClick={() => {
                    setKeys(v)
                    setMessage('')
                  }}
                >
                  {v ? tr('仅料号', 'Part numbers') : tr('含海空运数量', 'With quantities')}
                </button>
              ))}
            </div>
            <textarea
              aria-label={tr('所选明细', 'Selected rows')}
              readOnly
              rows={9}
              value={text}
              onFocus={(e) => e.target.select()}
            />
            <small role="status">
              {message ||
                tr(
                  '按勾选顺序排列。含前导零的料号，请在 Excel 中预设文本列。',
                  'Selection order. Set the part column to text in Excel to keep leading zeroes.',
                )}
            </small>
            <div className="modal-actions">
              <button className="secondary" onClick={close}>
                {tr('关闭', 'Close')}
              </button>
              <button
                className="primary"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(text)
                    setMessage(tr('已复制，可以粘贴到表格', 'Copied to clipboard'))
                  } catch {
                    setMessage(tr('请选中文本手动复制', 'Select text to copy manually'))
                  }
                }}
              >
                {tr('复制到剪贴板', 'Copy to clipboard')}
              </button>
            </div>
          </>
        )}
      </div>
    </Modal>
  )
}
