import { useEffect, useState } from 'react'
import { History } from 'lucide-react'
import { api } from '../api'
import { tr } from '../i18n'
import './recover-draft.css'
type Edits = Record<string, Record<string, string>>
type Stash = { revision: number; time: number; edits: Edits }
type Input = { id: string; input: Record<string, string> }
const fields = ['sea_plan_qty', 'air_plan_qty']
function read(key: string): Stash | null {
  try {
    const data = JSON.parse(sessionStorage.getItem(key) || 'null') as Stash | null
    if (!data?.edits || !Object.keys(data.edits).length || Date.now() - data.time > 86400000) {
      sessionStorage.removeItem(key)
      return null
    }
    return data
  } catch {
    return null
  }
}
export default function RecoverDraft({
  owner,
  batchId,
  version,
  revision,
  edits,
  change,
  disabled,
}: {
  owner: string
  batchId: string
  version: string
  revision: number
  edits: Edits
  change: (id: string, key: string, value: string, original: string) => void
  disabled: boolean
}) {
  const key = 'plan.reload.v1.' + owner + '.' + version
  const [candidate, setCandidate] = useState(() => read(key))
  const [loading, setLoading] = useState(false),
    [error, setError] = useState(false)
  const ids = Object.keys(edits)
  // Capture only a page unload. A confirmed in-app navigation is an intentional discard.
  useEffect(() => {
    if (!Object.keys(edits).length) return
    function capture() {
      try {
        sessionStorage.setItem(key, JSON.stringify({ revision, time: Date.now(), edits }))
        sessionStorage.setItem('plan.reload.target.' + owner, batchId)
      } catch {
        /* Browser storage may be disabled. */
      }
    }
    window.addEventListener('pagehide', capture)
    return () => window.removeEventListener('pagehide', capture)
  }, [key, revision, edits, batchId, owner])
  useEffect(() => {
    if (!loading) return
    const ctrl = new AbortController()
    async function restore() {
      if (!candidate || ids.length || candidate.revision !== revision || disabled) {
        setLoading(false)
        return
      }
      const list = Object.keys(candidate.edits)
      const inputs = new Map<string, Input['input']>()
      for (let n = 0; n < list.length; n += 64) {
        const page = await api<{ revision: number; items: Input[] }>(
          '/versions/' + version + '/table-rows',
          { revision, ids: list.slice(n, n + 64) },
          'POST',
          undefined,
          ctrl.signal,
        )
        if (page.revision !== revision) throw Error()
        page.items.forEach((row) => inputs.set(row.id, row.input))
      }
      if (ctrl.signal.aborted) return
      if (list.some((id) => !inputs.has(id))) throw Error()
      for (const id of list)
        for (const field of fields) {
          const value = candidate.edits[id][field]
          if (typeof value === 'string') change(id, field, value, String(inputs.get(id)?.[field] ?? ''))
        }
      discard()
    }
    void restore().catch(() => {
      if (!ctrl.signal.aborted) {
        setLoading(false)
        setError(true)
      }
    })
    return () => ctrl.abort()
  }, [loading, revision, disabled, edits])
  function discard() {
    try {
      sessionStorage.removeItem(key)
    } catch {}
    setCandidate(null)
  }
  if (!candidate) return null
  const mismatch = revision !== candidate.revision
  return (
    <div className="resume-draft" role="status">
      <History size={16} />
      <span>
        {tr('上次刷新前有 ', 'Before refresh: ')}
        {Object.keys(candidate.edits).length}
        {tr(' 行未保存', ' unsaved rows')} · {new Date(candidate.time).toLocaleTimeString()}
        {(error || mismatch) && (
          <small>{tr('版本或数据已变化，未恢复。', 'Version or data changed. No edits restored.')}</small>
        )}
        {!!ids.length && (
          <small>{tr('已有新输入，请先处理当前修改。', 'Resolve current edits first.')}</small>
        )}
      </span>
      <button className="text-button" disabled={loading} onClick={discard}>
        {tr('丢弃副本', 'Discard copy')}
      </button>
      <button
        className="secondary compact"
        disabled={loading || disabled || mismatch || !!ids.length}
        onClick={() => {
          setError(false)
          setLoading(true)
        }}
      >
        {loading ? tr('核对中…', 'Checking…') : tr('恢复到表格', 'Restore to grid')}
      </button>
    </div>
  )
}
