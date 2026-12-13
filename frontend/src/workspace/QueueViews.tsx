import { useState } from 'react'
import { Bookmark, Trash2 } from 'lucide-react'
import { Modal } from '../ui'
import { tr } from '../i18n'
import { planStateLabel } from '../api'
import { saved } from '../preferences'
import type { QueueFilters } from './useQueueFilters'
import './queue-views.css'

type Saved = { label: string; filters: Omit<QueueFilters, 'chosenPreview'> }
function read(key: string): Saved[] {
  try {
    const a = JSON.parse(saved(key) || '[]')
    return Array.isArray(a) ? a.filter((i) => i?.label && i.filters?.state) : []
  } catch {
    return []
  }
}
export default function QueueViews({
  id,
  view,
  filters,
  apply,
  warehouses,
}: {
  id: string
  view: string
  filters: QueueFilters
  apply: (f: QueueFilters) => void
  warehouses: string[]
}) {
  const [open, setOpen] = useState(false)
  const key = 'review.filters.v1.' + id + '.' + view
  const [items, setItems] = useState(() => read(key))
  const [name, setName] = useState('')
  const [error, setError] = useState(false)
  const { scopePeriod, scopeWarehouse, search, state, fromDay, toDay } = filters
  const current = { scopePeriod, scopeWarehouse, search, state, fromDay, toDay }
  function persist(next: Saved[]) {
    try {
      localStorage.setItem(key, JSON.stringify(next))
      setItems(next)
      setError(false)
      return true
    } catch {
      setError(true)
      return false
    }
  }
  function save() {
    const label = name.trim()
    if (label && persist([{ label, filters: current }, ...items.filter((i) => i.label !== label)]))
      setName('')
  }
  function description(f: Saved['filters']) {
    const extras: Record<string, string> = {
      all: '',
      pending: tr('待我处理', 'Mine'),
      active: tr('进行中', 'Active'),
      awaitingFinal: tr('待终审', 'Finalize'),
      completed: tr('已完成', 'Done'),
    }
    return (
      [
        f.scopeWarehouse,
        f.scopePeriod,
        extras[f.state] ?? planStateLabel(f.state),
        f.search,
        f.fromDay || f.toDay ? [f.fromDay || '…', f.toDay || '…'].join(' – ') : '',
      ]
        .filter(Boolean)
        .join(' · ') || tr('全部计划', 'All plans')
    )
  }
  const title = tr('常用筛选', 'Saved filters')
  return (
    <>
      <button
        aria-label={title}
        title={title}
        className="icon-button"
        onClick={() => {
          setItems(read(key))
          setName('')
          setOpen(true)
        }}
      >
        <Bookmark size={17} />
      </button>
      {open && (
        <Modal title={title} onClose={() => setOpen(false)}>
          <div className="modal-body queue-views">
            <strong>{description(current)}</strong>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                save()
              }}
            >
              <input
                aria-label={tr('筛选名称', 'Filter name')}
                value={name}
                maxLength={36}
                placeholder={tr('给当前筛选取名', 'Name this filter')}
                onChange={(e) => setName(e.target.value)}
              />
              <button className="primary" disabled={!name.trim()}>
                {items.some((i) => i.label === name.trim()) ? tr('更新', 'Update') : tr('保存', 'Save')}
              </button>
            </form>
            <small>
              {tr(
                '仅保存在本机此账号、当前页面。日期按选定的区间保存。',
                'Saved on this browser for this user and page. Dates stay fixed.',
              )}
            </small>
            {error && (
              <span role="alert">
                {tr('浏览器未能保存，请检查存储设置', 'Check browser storage settings')}
              </span>
            )}
            {items.map(({ label, filters: f }) => {
              const missing = f.scopeWarehouse && !warehouses.includes(f.scopeWarehouse)
              return (
                <div className="saved-view" key={label}>
                  <button
                    disabled={!!missing}
                    onClick={() => {
                      apply({ ...f, chosenPreview: undefined })
                      setOpen(false)
                    }}
                  >
                    <strong>{label}</strong>
                    <small>{missing ? tr('仓库已不可用', 'Warehouse unavailable') : description(f)}</small>
                  </button>
                  <button
                    className="icon-button"
                    aria-label={tr('删除 ', 'Remove ') + label}
                    onClick={() => persist(items.filter((i) => i.label !== label))}
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              )
            })}
          </div>
        </Modal>
      )}
    </>
  )
}
