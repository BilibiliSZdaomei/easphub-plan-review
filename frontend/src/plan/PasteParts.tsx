import { ClipboardList } from 'lucide-react'
import { useState, useEffect, useMemo } from 'react'
import { Modal } from '../ui'
import { tr } from '../i18n'
import { api } from '../api'
import './paste-parts.css'
type Choice = { value: string; label: string; count: number }
export default function PasteParts({
  version,
  apply,
  disabled,
  active,
}: {
  version: string
  apply: (keys: string[]) => void
  disabled: boolean
  active: boolean
}) {
  const [open, setOpen] = useState(false),
    [raw, setRaw] = useState('')
  const [options, setOptions] = useState<Choice[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!open) return
    const c = new AbortController()
    setOptions(null)
    setError('')
    api<{ options: Choice[] }>(
      '/versions/' + version + '/column-options/material_code',
      {},
      'POST',
      undefined,
      c.signal,
    )
      .then((r) => {
        if (!c.signal.aborted) setOptions(r.options)
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e.message)
      })
    return () => c.abort()
  }, [open, version])
  const { entries, unique, matches, missing } = useMemo(() => {
    const entries = raw
      .split(/[\n\r\t,;，；]+/)
      .map((v) => v.trim())
      .filter(Boolean)
    const unique = new Map(entries.map((v) => [v.toLowerCase(), v]))
    const matches = (options || []).filter((o) => unique.has(o.label.toLowerCase()))
    const found = new Set(matches.map((o) => o.label.toLowerCase()))
    const missing = [...unique].filter(([key]) => !found.has(key)).map(([, v]) => v)
    return { entries, unique, matches, missing }
  }, [raw, options])
  const label = tr('粘贴料号', 'Paste part numbers')
  return (
    <>
      <button
        title={label}
        aria-label={label}
        type="button"
        disabled={disabled}
        className="icon-button paste-open"
        aria-pressed={active}
        onClick={() => {
          setRaw('')
          setOpen(true)
        }}
      >
        <ClipboardList size={17} />
      </button>
      {open && (
        <Modal title={label} onClose={() => setOpen(false)}>
          <div className="modal-body paste-parts">
            <label>
              {tr('从 Excel 粘贴一列，或用逗号分隔', 'Paste an Excel column or comma-separated values')}
              <textarea
                autoFocus
                rows={5}
                maxLength={300000}
                value={raw}
                onChange={(e) => setRaw(e.target.value)}
              />
            </label>
            <div role="status">
              {error ||
                (!options ? (
                  tr('正在读取料号…', 'Loading parts…')
                ) : (
                  <>
                    {tr('命中 ', 'Matched ')}
                    <strong>{matches.length}</strong> / {unique.size} · {tr('重复 ', 'Duplicates ')}
                    {entries.length - unique.size} · {tr('未找到 ', 'Missing ')}
                    {missing.length}
                  </>
                ))}
            </div>
            {options && missing.length > 0 && (
              <label>
                {tr('未找到的料号 · 点击全选', 'Missing parts · Select all')}
                <textarea rows={3} readOnly value={missing.join('\n')} onFocus={(e) => e.target.select()} />
              </label>
            )}
            <small>
              {tr(
                '替换现有搜索与筛选，清空勾选。匹配结果不会自动勾选。',
                'Replaces search and filters. No rows will be selected.',
              )}
            </small>
            <div className="modal-actions">
              <button className="secondary" onClick={() => setOpen(false)}>
                {tr('取消', 'Cancel')}
              </button>
              <button
                className="primary"
                disabled={disabled || !matches.length}
                onClick={() => {
                  setOpen(false)
                  apply(matches.map((o) => o.value))
                }}
              >
                {tr('筛出 ', 'Show ')}
                {matches.reduce((sum, o) => sum + o.count, 0)}
                {tr(' 行', ' rows')}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </>
  )
}
