import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import type { InboxPage } from '../NotificationCenter'
import type { RefreshResult } from '../RefreshButton'
import type { BatchSummary, Warehouse } from './types'
type LoadError = (error: unknown, show: (msg: string) => void) => void

export function useWorkspaceData(
  userId: string | undefined,
  fail: LoadError,
  ready: () => void,
  listVisible: boolean,
) {
  const [batches, setBatches] = useState<BatchSummary[]>([])
  const [warehouses, setWarehouses] = useState<Warehouse[]>([])
  const [inboxPreview, setInboxPreview] = useState<InboxPage | null>(null)
  const [refresh, setRefresh] = useState(false)
  const [planReadError, setPlanReadError] = useState('')
  const [inboxReadError, setInboxReadError] = useState('')
  const plans = useRef<AbortController | null>(null)
  const inbox = useRef<AbortController | null>(null)

  const refreshInbox = useCallback(async (): Promise<RefreshResult> => {
    inbox.current?.abort()
    const request = new AbortController()
    inbox.current = request
    try {
      const result = await api<InboxPage>(
        '/notification-inbox?size=5',
        undefined,
        'GET',
        undefined,
        request.signal,
      )
      if (request.signal.aborted) return 'superseded'
      setInboxPreview(result)
      setInboxReadError('')
      return 'success'
    } catch (error) {
      if (request.signal.aborted) return 'superseded'
      if (error instanceof Error && 'status' in error && (error.status === 401 || error.status === 403))
        setInboxPreview(null)
      fail(error, setInboxReadError)
      return 'error'
    } finally {
      if (inbox.current === request) inbox.current = null
    }
  }, [fail])

  const load = useCallback(
    async (waitForInbox = false, background = false): Promise<RefreshResult> => {
      if (background && plans.current) return 'superseded'
      plans.current?.abort()
      const request = new AbortController()
      plans.current = request
      if (!background) setRefresh(true)
      const preview = background && inbox.current ? undefined : refreshInbox()
      try {
        const [nextBatches, nextWarehouses] = await Promise.all([
          api<BatchSummary[]>('/batches', undefined, 'GET', undefined, request.signal),
          background ? undefined : api<Warehouse[]>('/warehouses', undefined, 'GET', undefined, request.signal),
        ])
        if (request.signal.aborted) return 'superseded'
        setBatches(nextBatches)
        if (nextWarehouses) setWarehouses(nextWarehouses)
        setPlanReadError('')
        const status = waitForInbox && preview ? await preview : 'success'
        return request.signal.aborted ? 'superseded' : status
      } catch (error) {
        if (request.signal.aborted) return 'superseded'
        fail(error, setPlanReadError)
        return 'error'
      } finally {
        if (plans.current === request) {
          plans.current = null
          if (!background) {
            setRefresh(false)
            ready()
          }
        }
      }
    },
    [fail, ready, refreshInbox],
  )

  const cancel = useCallback(() => {
    plans.current?.abort()
    inbox.current?.abort()
    plans.current = null
    inbox.current = null
  }, [])
  useEffect(() => {
    if (!userId) {
      setRefresh(false)
      setBatches([])
      setWarehouses([])
      setInboxPreview(null)
      setPlanReadError('')
      setInboxReadError('')
      return
    }
    void load()
    return cancel
  }, [userId, cancel, load])

  useEffect(() => {
    if (!userId) return
    const onVisible = () => {
      if (document.visibilityState !== 'visible') return
      // A plan can enter the shared queue even when another reviewer received the notice.
      if (listVisible) void load(false, true)
      else if (!inbox.current) void refreshInbox()
    }
    const timer = window.setInterval(onVisible, 30000)
    window.addEventListener('focus', onVisible)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', onVisible)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [userId, listVisible, load, refreshInbox])
  return {
    batches,
    warehouses,
    inboxPreview,
    refresh,
    planReadError,
    inboxReadError,
    setPlanReadError,
    setInboxReadError,
    load,
    refreshInbox,
    cancel,
  }
}
