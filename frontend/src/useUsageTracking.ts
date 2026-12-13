import {useEffect,useRef} from 'react'
import {BASE,sessionCsrf} from './api'
type UsagePage='home'|'plans'|'detail'|'history'|'data'|'rules'|'accounts'|'inbox'|'profile'|'usage'

type Device='mobile'|'desktop'
type UsageEvent={kind:'view';page:UsagePage;device:Device}
type Batch={batch_id:string;sent_at:number;events:UsageEvent[]}
const device=():Device=>window.matchMedia('(max-width: 760px)').matches?'mobile':'desktop'
const visible=()=>document.visibilityState==='visible'
function batchId(){
  const bytes=crypto.getRandomValues(new Uint8Array(16))
  bytes[6]=(bytes[6]&15)|64
  bytes[8]=(bytes[8]&63)|128
  const hex=Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('')
  return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-')
}

function startUsage(initialPage:UsagePage,csrf:string){
  let page=initialPage, opened=false, closed=false, sending=false
  let retryAt=0, delay=1500
  let current:Batch|null=null, timer:number|undefined
  const pending:UsageEvent[]=[]
  function schedule(ms:number){
    if(timer!==undefined||closed)return
    timer=window.setTimeout(()=>{timer=undefined;void flush()},ms)
  }
  async function flush(){
    if(closed||sending||(!current&&!pending.length))return
    if(Date.now()<retryAt){schedule(retryAt-Date.now());return}
    if(!current)current={batch_id:batchId(),sent_at:Math.floor(Date.now()/1000),events:pending.splice(0,60)}
    sending=true
    try{
      const r=await fetch(BASE+'/usage/events',{method:'POST',credentials:'same-origin',keepalive:true,
        headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(current)})
      if(r.status===401||r.status===403){closed=true;pending.length=0;current=null;return}
      if(!r.ok&&(r.status>=500||r.status===429))throw new Error('retry')
      current=null;delay=1500;retryAt=0
    }catch{
      if(current&&Date.now()/1000-current.sent_at>86400)current=null
      retryAt=Date.now()+delay;delay=Math.min(delay*2,60000)
    }finally{
      sending=false
      if(current||pending.length)schedule(Math.max(100,retryAt-Date.now()))
    }
  }
  function show(){
    if(!closed&&!opened&&visible()&&pending.length<240){
      opened=true
      pending.push({kind:'view',page,device:device()})
      schedule(120)
    }
  }
  function visibility(){if(visible())show();else void flush()}
  document.addEventListener('visibilitychange',visibility)
  window.addEventListener('pagehide',flush)
  show()
  return {
    visit(next:UsagePage){page=next;opened=false;show()},
    close(){
      void flush()
      closed=true;window.clearTimeout(timer)
      document.removeEventListener('visibilitychange',visibility)
      window.removeEventListener('pagehide',flush)
    },
    flush,
  }
}

const views:Record<string,UsagePage>={home:'home',plans:'plans',plan:'detail',history:'history',data:'data',catalogs:'data',rules:'rules',materials:'rules',accounts:'accounts',inbox:'inbox',profile:'profile',myUsage:'usage',teamUsage:'usage'}
export function useUsageTracking(userId:string|undefined,view:string,detailKey:string|null){
  const page=views[view]??'home'
  const visitKey=page==='detail'?page+'-'+detailKey:view
  const latest=useRef({page,visitKey})
  latest.current={page,visitKey}
  const tracker=useRef<ReturnType<typeof startUsage>|null>(null),previous=useRef('')
  useEffect(()=>{
    if(!userId)return
    previous.current=latest.current.visitKey
    const instance=startUsage(latest.current.page,sessionCsrf())
    tracker.current=instance
    return ()=>{instance.close();tracker.current=null}
  },[userId])
  useEffect(()=>{
    if(!tracker.current||previous.current===visitKey)return
    previous.current=visitKey;tracker.current.visit(page)
  },[page,visitKey])
  return ()=>tracker.current?.flush()
}
