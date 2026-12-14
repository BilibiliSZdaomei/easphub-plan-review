import { useEffect, useLayoutEffect, useState } from 'react'
import { History } from 'lucide-react'
import { api } from '../api'
import { tr } from '../i18n'
import './recover-draft.css'
import {
  checkedQuantities,
  draftKey,
  parseCopy,
  quantitiesOnly,
  retention,
  type QuantityEdits,
} from './draftRecovery'

function removeCopy(key: string) {
  try {
    sessionStorage.removeItem(key)
  } catch {
    // Storage is optional. A blocked store must never interrupt editing.
  }
}

function readCopy(key: string) {
  try {
    return parseCopy(sessionStorage.getItem(key) || '', Date.now())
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
  restore,
  disabled,
}: {
  owner: string
  batchId: string
  version: string
  revision: number
  edits: QuantityEdits
  restore: (values: QuantityEdits) => void
  disabled: boolean
}) {
  const key = draftKey(owner, batchId, version)
  const [candidate, setCandidate] = useState(() => readCopy(key))
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<'stale' | 'retry' | ''>('')
  const dirty = Object.keys(edits).length > 0
  const mismatch = !!candidate && (revision !== candidate.revision || error === 'stale')
  useEffect(() => {
    if (!candidate) {
      removeCopy(key)
      return
    }
    const timer = window.setTimeout(
      () => {
        removeCopy(key)
        setCandidate(null)
      },
      Math.max(0, candidate.time + retention - Date.now()),
    )
    return () => window.clearTimeout(timer)
  }, [candidate, key])
  useLayoutEffect(() => {
    if (!dirty) return
    function capture() {
      try {
        const copy = { revision, time: Date.now(), edits: quantitiesOnly(edits) }
        if (!Object.keys(copy.edits).length) return
        sessionStorage.setItem(key, JSON.stringify(copy))
      } catch {
        // Keep the normal browser unload warning even if per-tab storage is unavailable.
      }
    }
    window.addEventListener('pagehide', capture)
    return () => window.removeEventListener('pagehide', capture)
  }, [key, revision, edits, dirty, batchId, owner])

  useLayoutEffect(() => {
    if (!loading) return
    if (!candidate || dirty || disabled || mismatch) {
      setLoading(false)
      return
    }
    const ctrl = new AbortController()
    void checkedQuantities(candidate, (ids) =>
      api('/versions/' + version + '/table-rows', { revision, ids }, 'POST', undefined, ctrl.signal),
    )
      .then((values) => {
        if (ctrl.signal.aborted || Date.now() >= candidate.time + retention) return
        restore(values)
        discard()
      })
      .catch((reason) => {
        if (ctrl.signal.aborted) return
        setLoading(false)
        setError(
          reason?.message === 'stale' || [403, 404, 409, 422].includes(reason?.status) ? 'stale' : 'retry',
        )
      })
    return () => ctrl.abort()
  }, [loading, revision, version, disabled, mismatch, dirty, candidate, restore])

  function discard() {
    removeCopy(key)
    setCandidate(null)
  }
  if (!candidate) return null
  return (
    <div className="resume-draft" role="status">
      <History size={16} />
      <span>
        {tr('上次刷新前有 ', 'Before refresh: ')}
        {Object.keys(candidate.edits).length}
        {tr(' 行未保存，恢复后仍需保存', ' unsaved rows. Save after restoring.')} ·{' '}
        {new Date(candidate.time).toLocaleTimeString()}
        {mismatch && (
          <small>{tr('版本或数据已变化，未恢复。', 'Version or data changed. No edits restored.')}</small>
        )}
        {error === 'retry' && (
          <small>
            {tr('核对失败，副本已保留，请重试。', 'Check failed. Your copy is still available. Try again.')}
          </small>
        )}
        {dirty && <small>{tr('已有新输入，请先处理当前修改。', 'Resolve current edits first.')}</small>}
      </span>
      <button className="text-button" disabled={loading} onClick={discard}>
        {tr('丢弃副本', 'Discard copy')}
      </button>
      <button
        className="secondary compact"
        disabled={loading || disabled || mismatch || dirty}
        onClick={() => {
          setError('')
          setLoading(true)
        }}
      >
        {loading ? tr('核对中…', 'Checking…') : tr('恢复到表格', 'Restore to grid')}
      </button>
    </div>
  )
}
