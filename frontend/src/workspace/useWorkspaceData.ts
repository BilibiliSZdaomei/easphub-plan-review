import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { usePlanVisibility } from '../plan/usePlanVisibility'
import {useLanguage, warehouseName} from '../i18n'
import type {QueueFilters} from './useQueueFilters'
export type QueuePage={rows:BatchSummary[];counts:Record<string,number>;total:number;due:number;
  page:number;pages:number;start:number;has_legacy:boolean;people:[string,string][];periods:[string,string,string][]}

function dayBoundary(day:string, next=false){
  if(!day)return ''
  const date=new Date(day+'T00:00:00')
  if(!Number.isFinite(date.getTime()))return ''
  if(next)date.setDate(date.getDate()+1)
  return date.toISOString().slice(0,19)
}
import type { InboxPage } from '../NotificationCenter'
import type { RefreshResult } from '../RefreshButton'
import type { BatchSummary, Warehouse } from './types'
type LoadError = (error: unknown, show: (msg: string) => void) => void

export function useWorkspaceData(
  userId: string | undefined,
  fail: LoadError,
  ready: () => void,
  listVisible: boolean,
  view:string,
  filters:QueueFilters,
) {
  const language=useLanguage()
  const [pageData,setPageData]=useState<QueuePage>()
  const params = new URLSearchParams({view:listVisible?view:'home',page:String(filters.page),state:filters.state,
    category:filters.category,search:filters.search.trim(),owner:filters.scopeOwner,warehouse:filters.scopeWarehouse,
    period:filters.scopePeriod,start:dayBoundary(filters.fromDay),end:dayBoundary(filters.toDay,true)})
  const query=params.toString()
  const currentWarehouses=useRef<Warehouse[]>([])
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
        const params=new URLSearchParams(query)
        if(language==='en' && params.get('search')){
          for(const w of currentWarehouses.current)params.append('aliases',w.code+'='+warehouseName(w.name))
        }
        const [nextPage, nextWarehouses] = await Promise.all([
          api<QueuePage>('/batch-page?'+params, undefined, 'GET', undefined, request.signal),
          background ? undefined : api<Warehouse[]>('/warehouses', undefined, 'GET', undefined, request.signal),
        ])
        if (request.signal.aborted) return 'superseded'
        setBatches(nextPage.rows)
        setPageData(nextPage)
        if (nextWarehouses) {
          currentWarehouses.current=nextWarehouses
          setWarehouses(nextWarehouses)
        }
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
    [fail, ready, refreshInbox, query, language],
  )

  const watched = userId ? [
    ...(listVisible ? batches.map(b => b.id) : []),
    ...(inboxPreview?.items.map(item => item.batch_id) ?? []),
  ] : []
  usePlanVisibility(watched, missing => {
    if (!missing.size) {
      void load(false, true)
      return
    }
    setInboxPreview(old => old && ({ ...old, items: old.items.filter(n => !missing.has(n.batch_id)) }))
    if (listVisible) {
      setBatches(rows => rows.filter(b => !missing.has(b.id)))
      setPageData(old => old && ({ ...old, rows: old.rows.filter(b => !missing.has(b.id)) }))
      void load(true)
    } else void refreshInbox()
  }, { labels: listVisible ? batches : [] })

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
      setPageData(undefined)
      currentWarehouses.current=[]
      setWarehouses([])
      setInboxPreview(null)
      setPlanReadError('')
      setInboxReadError('')
      return
    }
    const timer=window.setTimeout(()=>void load(),filters.search.trim()?180:0)
    return ()=>{clearTimeout(timer);cancel()}
  }, [userId, cancel, load, filters.search])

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
    pageData,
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
