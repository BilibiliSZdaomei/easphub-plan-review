import {useCallback,useEffect,useRef,useState} from 'react'
import {api} from './api'
import type {RefreshResult} from './RefreshButton'

// Retain the last response while the same view refreshes. A new path never displays it as a current result.
export function useRefreshQuery<T>(path:string|null,revision=0,interval=0){
  const active=useRef<AbortController|null>(null)
  const [stored,setStored]=useState<{path:string;data:T}|null>(null)
  const [failure,setFailure]=useState<{path:string;message:string}|null>(null)
  const [pending,setPending]=useState(false)
  const refresh=useCallback(async():Promise<RefreshResult>=>{
    if(!path)return 'superseded'
    active.current?.abort()
    const controller=new AbortController()
    active.current=controller;setPending(true);setFailure(null)
    try{
      const data=await api<T>(path,undefined,'GET',undefined,controller.signal)
      if(controller.signal.aborted)return 'superseded'
      setStored({path,data})
      return 'success'
    }catch(e){
      if(controller.signal.aborted)return 'superseded'
      if(e instanceof Error&&'status' in e&&(e.status===401||e.status===403))setStored(null)
      setFailure({path,message:e instanceof Error?e.message:String(e)})
      return 'error'
    }finally{
      if(active.current===controller){active.current=null;setPending(false)}
    }
  },[path])
  useEffect(()=>{
    if(!path){setPending(false);return}
    void refresh()
    const refreshVisible=()=>{if(!document.hidden&&!active.current)void refresh()}
    const timer=interval?window.setInterval(refreshVisible,interval):undefined
    if(interval)document.addEventListener('visibilitychange',refreshVisible)
    return ()=>{
      active.current?.abort();active.current=null
      window.clearInterval(timer)
      if(interval)document.removeEventListener('visibilitychange',refreshVisible)
    }
  },[path,revision,interval,refresh])
  return {refresh,pending,data:stored?.path===path?stored?.data:undefined,lastData:stored?.data,error:failure?.path===path?failure?.message:undefined}
}
