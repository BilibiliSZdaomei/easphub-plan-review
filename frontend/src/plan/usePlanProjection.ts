import type { RefObject } from 'react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { systemText } from '../i18n'
import { type HistoryDirection } from '../PlanUndo'
import { TableState } from '../ReviewTable'
import { followsWorkflow, type PlanDestination } from './workflow'
import { accessLost } from './visibility'
type ProjectionContext = {
  batchId: string
  initialVersion?: string
  resume?: { identity: () => string; apply: () => void }
  entryTarget: RefObject<PlanDestination | null | undefined>
  userId: string
  versionQuery: string
  queryIdentity: string
  q: string
  tableState: TableState
  page: number
  setPage: (value: number) => void
  dirty: boolean
  lock: RefObject<boolean>
  hasRedo: boolean
  setSavedStepsToDraft: React.Dispatch<React.SetStateAction<number>>
  clearLocalHistory: () => void
  onRoundAdvanced: () => void
}
export function usePlanProjection({
  batchId,
  initialVersion,
  resume,
  entryTarget,
  userId,
  versionQuery,
  queryIdentity,
  q,
  tableState,
  page,
  setPage,
  dirty,
  lock,
  hasRedo,
  setSavedStepsToDraft,
  clearLocalHistory,
  onRoundAdvanced,
}: ProjectionContext) {
  const [batch, setBatch] = useState<any>(null),
    [ver, setVer] = useState<any>(null),
    [versionId, setVersionId] = useState('')
  const requestSeq = useRef(0)
  const lastSearch = useRef(q)
  const typedQuery = useRef('')
  const runSearch = useRef<(() => void) | null>(null)
  const loadedPath = useRef('')
  const [readError, setReadError] = useState('')
  const [unavailable, setUnavailable] = useState(false)
  function markUnavailable() {
    ++requestSeq.current
    setUnavailable(true)
  }
  const staleRows = Boolean(ver && loadedPath.current !== versionId + queryIdentity)
  const draftBase = useRef<{ scope: string; revision: number } | null>(null)
  const dirtyRef = useRef(false)
  dirtyRef.current = dirty
  async function load(
    id?: string,
    refreshBatch = true,
    move?: { direction: HistoryDirection; from: number; to: number },
    signal?: AbortSignal,
  ) {
    const seq = ++requestSeq.current
    const overview = '/batches/' + batchId + '?include_events=false'
    setReadError('')
    try {
      const entry = !id && !ver && !versionId ? resume : undefined
      const query = versionQuery + (entry ? '&resume=true' : '')
      const readTable = (vid: string) =>
        api('/versions/' + vid + '/table' + query, tableState.filters, 'POST', undefined, signal)
      const hint =
        id ||
        versionId ||
        (entryTarget.current?.section === 'material' || entryTarget.current?.section === 'round'
          ? entryTarget.current.round
          : !entryTarget.current && !batch
            ? initialVersion
            : undefined)
      const [overviewData, earlyVersion] = await Promise.all([
        refreshBatch || !batch || !versionId ? api(overview, undefined, 'GET', undefined, signal) : batch,
        hint ? readTable(hint) : null,
      ])
      if (signal?.aborted || seq !== requestSeq.current) return
      let summary = overviewData
      const target = entryTarget.current
      const round =
        target &&
        summary.versions.find(
          (v: { id: string; state: string }) =>
            v.id === target.round &&
            (target.section !== 'released' || ['RELEASED_WITH_RETURNS', 'APPROVED'].includes(v.state)),
        )
      const requested = id || versionId || round?.id
      let vid = requested || summary.current_id
      let version = vid === hint && earlyVersion ? earlyVersion : await readTable(vid)
      if (signal?.aborted || seq !== requestSeq.current) return
      if (
        summary.current_id !== version.batch_current_id ||
        summary.state !== version.batch_state ||
        summary.updated_at !== version.batch_updated_at ||
        (version.batch_warehouse !== undefined && version.batch_warehouse !== summary.warehouse) ||
        (version.batch_title !== undefined && version.batch_title !== summary.title)
      ) {
        summary = await api(overview, undefined, 'GET', undefined, signal)
        if (signal?.aborted || seq !== requestSeq.current) return
      }
      if (summary.current_id !== vid) {
        // The plan can be returned between reading the overview and fetching a filtered page.
        if (!requested) {
          vid = summary.current_id
          version = await readTable(vid)
          if (signal?.aborted || seq !== requestSeq.current) return
        } else if (ver?.id === vid && followsWorkflow(ver) && !lock.current && !dirtyRef.current) {
          onRoundAdvanced()
          return
        }
      }
      const scope = [userId, vid, version.batch_current_id, version.state, version.reviewer_id].join('/')
      const previous = draftBase.current
      if (previous && (previous.scope !== scope || previous.revision !== version.revision)) {
        if (dirtyRef.current && !lock.current) {
          setReadError(systemText('计划已在其他页面更新。请核对未保存的数量，放弃修改并刷新后可重新填写。'))
          return
        }
        if (
          move &&
          hasRedo &&
          previous.scope === scope &&
          previous.revision === move.from &&
          version.revision === move.to
        ) {
          setSavedStepsToDraft((depth) => (move.direction === 'undo' ? depth + 1 : Math.max(0, depth - 1)))
        } else clearLocalHistory()
      }
      draftBase.current = { scope, revision: version.revision }
      if (entry && version.resumed) {
        // Apply the tab and its rows together so the query effect has nothing to refetch.
        loadedPath.current = vid + entry.identity()
        entry.apply()
      } else loadedPath.current = vid + queryIdentity
      setBatch(summary)
      setVer(version)
      setVersionId(vid)
      const last = Math.max(1, Math.ceil(version.total / version.page_size))
      if (page > last) setPage(last)
    } catch (e: any) {
      if (signal?.aborted || seq !== requestSeq.current) return
      if (ver && accessLost(e)) markUnavailable()
      else setReadError(e.message)
    }
  }
  useEffect(() => {
    if (unavailable) return
    const typing = Boolean(q && ver && typedQuery.current === q && lastSearch.current !== q)
    typedQuery.current = ''
    if (ver?.id === versionId && loadedPath.current === versionId + queryIdentity) {
      ++requestSeq.current
      if (lastSearch.current !== q) setReadError('')
      lastSearch.current = q
      return
    }
    const controller = new AbortController()
    let timer: number | undefined
    const fetchPage = () => {
      window.clearTimeout(timer)
      runSearch.current = null
      lastSearch.current = q
      void load(undefined, false, undefined, controller.signal)
    }
    // Pasting a material code, committing an IME candidate or pressing Enter
    // should not incur the delay used to group successive keystrokes.
    ++requestSeq.current
    if (typing) {
      runSearch.current = fetchPage
      timer = window.setTimeout(fetchPage, 85)
    } else fetchPage()
    return () => {
      runSearch.current = null
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [batchId, versionId, queryIdentity, unavailable])
  function applySavedPage(update: any, priorRevision: number, affected: Set<string>) {
    ++requestSeq.current
    if (draftBase.current) draftBase.current.revision = update.revision
    setVer((current: any) => {
      let items = update.items
      if (current.revision === priorRevision && update.page_ids) {
        const loaded = new Map(
          current.items.filter((r: any) => !affected.has(r.id)).map((r: any) => [r.id, r]),
        )
        for (const row of items) loaded.set(row.id, row)
        items = update.page_ids.filter((id: string) => loaded.has(id)).map((id: string) => loaded.get(id))
      }
      return {
        ...current,
        ...update,
        items,
        page_ids: update.page_ids,
        page_positions: update.page_positions,
      }
    })
    setBatch((current: any) => ({
      ...current,
      state: update.batch_state,
      title: update.batch_title ?? current.title,
      updated_at: update.batch_updated_at,
      revision: update.revision,
      summary: update.summary,
      versions: current.versions.map((v: any) => (v.id === update.id ? { ...v, state: update.state } : v)),
    }))
    setPage(Math.min(page, Math.max(1, Math.ceil(update.total / update.page_size))))
  }
  const pagePositions = useMemo(() => {
    if (!ver?.page_positions) return null
    return new Map<string, number>(ver.page_ids.map((id: string, i: number) => [id, ver.page_positions[i]]))
  }, [ver?.page_ids, ver?.page_positions])
  async function loadRows(ids: string[], signal: AbortSignal) {
    const identity = loadedPath.current,
      initial = ver
    try {
      const positions = pagePositions ? ids.map((id) => pagePositions.get(id)) : undefined
      const data = await api(
        '/versions/' + initial.id + '/table-rows',
        { revision: initial.revision, ids, positions },
        'POST',
        undefined,
        signal,
      )
      if (!signal.aborted && loadedPath.current === identity)
        setVer((current: any) => {
          if (current?.page_ids !== initial.page_ids || current.revision !== data.revision) return current
          const loaded = new Map([...current.items, ...data.items].map((r) => [r.id, r]))
          return {
            ...current,
            items: current.page_ids
              .filter((id: string) => loaded.has(id))
              .map((id: string) => loaded.get(id)),
          }
        })
    } catch (e: any) {
      if (!signal.aborted && loadedPath.current === identity) {
        if (accessLost(e)) markUnavailable()
        else if (e.status === 409 && !lock.current) void load(initial.id, true)
      }
      throw e
    }
  }

  return {
    batch,
    unavailable,
    markUnavailable,
    setPlanTitle: (title: string) => {
      setBatch((current: any) => ({ ...current, title }))
      setVer((current: any) => current && ({ ...current, batch_title: title }))
    },
    ver,
    versionId,
    setVersionId,
    setVer,
    requestSeq,
    loadedPath,
    typedQuery,
    runSearch,
    readError,
    setReadError,
    staleRows,
    load,
    applySavedPage,
    loadRows,
  }
}
