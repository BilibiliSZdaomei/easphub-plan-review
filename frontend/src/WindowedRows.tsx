import {ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react'
import {tr} from './i18n'

type Props = {rows:any[]; pageIds?:string[]; loadRows:(ids:string[],signal:AbortSignal)=>Promise<void>;
  columns:number; inert:boolean; children:(row:any)=>ReactNode}
const ESTIMATE = 48
const OVERSCAN = 12
const WINDOW = 64

function rowAt(offsets:number[], position:number){
  let lo=0, hi=offsets.length-1
  while(lo<hi){
    const mid=Math.ceil((lo+hi)/2)
    if(offsets[mid]<=position)lo=mid
    else hi=mid-1
  }
  return lo
}

// The same row renderer and checkboxes serve every page size. Row heights may
// vary with material labels, review reasons, column widths and compact mode.
export default function WindowedRows({rows,pageIds,loadRows,columns,inert,children}:Props){
  const body=useRef<HTMLTableSectionElement>(null)
  const heights=useRef(new Map<string,number>())
  const [revision,measure]=useState(0)
  const [viewport,setViewport]=useState({top:0,height:720})
  const ids=useMemo(()=>pageIds??rows.map(row=>row.id as string),[pageIds,rows])
  const byId=useMemo(()=>new Map(rows.map(row=>[row.id,row])),[rows])
  const virtual=!!pageIds||ids.length>100
  const offsets=useMemo(()=>{
    const result=[0]
    if(virtual)for(const id of ids)result.push(result[result.length-1]+(heights.current.get(id)??ESTIMATE))
    return result
  },[virtual,ids,revision])
  const first=virtual?Math.max(0,rowAt(offsets,viewport.top)-OVERSCAN):0
  const last=virtual?Math.min(ids.length,rowAt(offsets,viewport.top+viewport.height)+1+OVERSCAN):ids.length
  const loader=useRef(loadRows)
  useLayoutEffect(()=>{loader.current=loadRows},[loadRows])
  const [failed,setFailed]=useState(''),[retry,setRetry]=useState(0)
  const visibleIds=useMemo(()=>ids.slice(first,last),[ids,first,last])
  const missing=pageIds?visibleIds.findIndex(id=>!byId.has(id)):-1
  const onscreen=virtual?Math.max(0,rowAt(offsets,viewport.top)-first+1):0
  const visibleMissing=visibleIds.findIndex((id,i)=>i>=onscreen&&!byId.has(id))
  const messageRow=visibleMissing>=0?visibleMissing:missing
  const start=missing<0?-1:Math.floor((first+missing)/WINDOW)*WINDOW
  useEffect(()=>{
    if(inert||!pageIds||start<0)return
    const controller=new AbortController()
    setFailed('')
    loader.current(pageIds.slice(start,start+WINDOW),controller.signal).catch((error:Error)=>{
      if(!controller.signal.aborted)setFailed(error.message||tr('读取失败','Could not load rows'))
    })
    return ()=>controller.abort()
  },[pageIds,start,inert,retry])
  useLayoutEffect(()=>{
    const scroll=body.current?.closest<HTMLElement>('.plan-scroll')
    if(!virtual||!scroll)return
    const update=()=>{
      const top=Math.max(0,scroll.getBoundingClientRect().top-(body.current?.getBoundingClientRect().top??0))
      const height=scroll.clientHeight
      setViewport(v=>v.top===top&&v.height===height?v:{top,height})
    }
    const observer=new ResizeObserver(update)
    observer.observe(scroll)
    scroll.addEventListener('scroll',update,{passive:true})
    update()
    return ()=>{observer.disconnect();scroll.removeEventListener('scroll',update)}
  },[virtual])
  useLayoutEffect(()=>{
    if(!virtual||!body.current)return
    const elements=Array.from(body.current.querySelectorAll<HTMLTableRowElement>('tr[data-material-row]'))
    const observer=new ResizeObserver(entries=>{
      let changed=false
      for(const entry of entries){
        const el=entry.target as HTMLTableRowElement
        const height=entry.borderBoxSize?.[0]?.blockSize ?? el.getBoundingClientRect().height
        const id=el.dataset.materialRow
        if(id && height>0 && heights.current.get(id)!==height){
          heights.current.set(id,height)
          changed=true
        }
      }
      if(changed)measure(n=>n+1)
    })
    elements.forEach(el=>observer.observe(el,{box:'border-box'}))
    return ()=>observer.disconnect()
  },[virtual,rows,first,last])
  // Wheel and trackpad events frequently move a few pixels within the same row.
  // Keep the existing cells while the visible range and data are unchanged.
  const visibleRows=useMemo(()=>visibleIds.map((id,i)=>{
      const row=byId.get(id)
      if(row)return children(row)
      return <tr key={id} aria-busy={!failed} className="row-placeholder" style={{height:ESTIMATE}}>
        <td colSpan={columns}>{i===messageRow&&(failed?<><span role="alert">{failed} </span>
          <button className="text-button" onClick={()=>setRetry(n=>n+1)}>{tr('重试','Retry')}</button></>:tr('正在读取…','Loading…'))}</td>
      </tr>
    }),[visibleIds,byId,children,columns,messageRow,failed])
  function spacer(height:number){
    return height>0?<tr aria-hidden="true" className="row-spacer"><td colSpan={columns} style={{height,padding:0,border:0,lineHeight:0}}/></tr>:null
  }
  return <tbody ref={body} inert={inert}>
    {virtual&&spacer(offsets[first])}
    {visibleRows}
    {virtual&&spacer(offsets[ids.length]-offsets[last])}
  </tbody>
}
