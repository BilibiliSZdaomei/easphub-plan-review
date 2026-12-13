import { useState, useMemo } from 'react'
import { Bookmark, BookmarkCheck, Trash2 } from 'lucide-react'
import { Modal } from '../ui'
import { tr } from '../i18n'
import { saved } from '../preferences'
import './revisit.css'
type Marker = { id: string; code: string }
function load(key: string): Marker[] {
  try {
    const rows = JSON.parse(saved(key) || '[]')
    return Array.isArray(rows) ? rows.filter((r) => r?.id && r.code) : []
  } catch {
    return []
  }
}
export default function useRevisit(owner: string, version: string | undefined) {
  const key = 'plan.revisit.v1.' + owner + '.' + version
  const [session, setSession] = useState<{ key: string; list: Marker[] } | null>(null)
  const stored = useMemo(() => (version ? load(key) : []), [key, version])
  const list = session?.key === key ? session.list : stored
  const [show, setShow] = useState(false)
  const [temporary, setTemporary] = useState(false)
  function toggle(marker: Marker) {
    const next = list.some((m) => m.id === marker.id)
      ? list.filter((m) => m.id !== marker.id)
      : [...list, marker]
    setSession({ key, list: next })
    try {
      localStorage.setItem(key, JSON.stringify(next))
      setTemporary(false)
    } catch {
      setTemporary(true)
    }
  }
  function pin(id: string, code: string) {
    const pinned = list.some((m) => m.id === id)
    const label = pinned ? tr('已标记', 'Marked') : tr('稍后再看', 'Revisit')
    return (
      <button
        type="button"
        className="pin-material"
        aria-pressed={pinned}
        onClick={() => toggle({ id, code })}
      >
        {pinned ? <BookmarkCheck size={14} /> : <Bookmark size={14} />}
        {label}
        {temporary && tr(' · 仅本次', ' · Temporary')}
      </button>
    )
  }
  const title = tr('稍后再看', 'Revisit')
  function dialog(open: (id: string, ids: string[]) => void) {
    return (
      show && (
        <Modal title={title + ' · ' + list.length} onClose={() => setShow(false)}>
          <div className="modal-body revisit-list">
            <small>
              {tr(
                '本机个人标记 · 仅当前版本 · 不改变复审状态',
                'Private marks on this browser and version. No review decision is changed.',
              )}
            </small>
            {!list.length && (
              <p>
                {tr(
                  '打开物料详情，点击「稍后再看」即可加入。',
                  'Open a material and select Revisit to mark it.',
                )}
              </p>
            )}
            {list.map((m) => (
              <div key={m.id}>
                <button
                  className="text-button"
                  onClick={() => {
                    setShow(false)
                    open(
                      m.id,
                      list.map((i) => i.id),
                    )
                  }}
                >
                  {m.code}
                </button>
                <button
                  className="icon-button"
                  aria-label={tr('移除 ', 'Remove ') + m.code}
                  onClick={() => toggle(m)}
                >
                  <Trash2 size={15} />
                </button>
              </div>
            ))}
          </div>
        </Modal>
      )
    )
  }
  return { pin, dialog, count: list.length, show: () => setShow(true) }
}
