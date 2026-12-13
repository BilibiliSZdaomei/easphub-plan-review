import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import type { InboxPage } from '../NotificationCenter'
import type { RefreshResult } from '../RefreshButton'
import type { BatchSummary, Warehouse } from './types'
type LoadError = (error: unknown, show: (msg: string) => void) => void

export function useWorkspaceData(userId: string | undefined, fail: LoadError, ready: () => void) {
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
    async (waitForInbox = false): Promise<RefreshResult> => {
      plans.current?.abort()
      const request = new AbortController()
      plans.current = request
      setRefresh(true)
      const preview = refreshInbox()
      try {
        const [nextBatches, nextWarehouses] = await Promise.all([
          api<BatchSummary[]>('/batches', undefined, 'GET', undefined, request.signal),
          api<Warehouse[]>('/warehouses', undefined, 'GET', undefined, request.signal),
        ])
        if (request.signal.aborted) return 'superseded'
        setBatches(nextBatches)
        setWarehouses(nextWarehouses)
        setPlanReadError('')
        const status = waitForInbox ? await preview : 'success'
        return request.signal.aborted ? 'superseded' : status
      } catch (error) {
        if (request.signal.aborted) return 'superseded'
        fail(error, setPlanReadError)
        return 'error'
      } finally {
        if (plans.current === request) {
          plans.current = null
          setRefresh(false)
          ready()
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
    const onVisible = () => {
      if (document.visibilityState === 'visible' && !inbox.current) void refreshInbox()
    }
    const timer = window.setInterval(onVisible, 30000)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
      cancel()
    }
  }, [userId, cancel, load, refreshInbox])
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
