import {useEffect,useLayoutEffect,useRef,useState,type KeyboardEvent} from 'react'
import {Check,Copy} from 'lucide-react'
import {systemText,tr} from './i18n'
import {allowMotion} from './motion'

const sections=['action','reference','evidence','trail'] as const
const names=()=>[systemText('计划与处理'),systemText('基础数据'),systemText('计算依据'),tr('操作记录','Activity history')]

export function DrawerTabs({tab,setTab,busy}:{tab:string;setTab:(tab:string)=>void;busy:boolean}){
 const strip=useRef<HTMLDivElement>(null)
 const labels=names()
 const active=sections.findIndex(value=>value===tab)
 const last=useRef(active)
 useLayoutEffect(()=>{
  const body=strip.current?.nextElementSibling
  const delta=active-last.current
  last.current=active
  if(!delta||!(body instanceof HTMLElement))return
  body.scrollTop=0
  if(!allowMotion())return
  const move=body.animate([{opacity:.62,translate:`${Math.sign(delta)*8}px 0`},{opacity:1,translate:'0 0'}],
   {duration:170,easing:'cubic-bezier(.2,.78,.24,1)'})
  return ()=>move.cancel()
 },[active])
 function navigate(e:KeyboardEvent<HTMLDivElement>){
  if(busy||e.ctrlKey||e.altKey||e.metaKey||e.nativeEvent.isComposing)return
  const items=Array.from(e.currentTarget.querySelectorAll('button'))
  const from=items.indexOf(e.target as HTMLButtonElement)
  if(from<0)return
  const n=items.length
  const next=e.key==='Home'?0:e.key==='End'?n-1:e.key==='ArrowRight'?(from+1)%n:e.key==='ArrowLeft'?(from+n-1)%n:null
  if(next===null)return
  e.preventDefault()
  items[next].focus({preventScroll:true})
  setTab(sections[next])
 }
 return <div ref={strip} className="drawer-tabs" role="group" aria-label={tr('物料信息','Material information')}
   data-index={active} onKeyDown={navigate}>
   {sections.map((key,index)=><button key={key} type="button" disabled={busy} aria-pressed={tab===key}
    className={tab===key?'active':''} onClick={()=>setTab(key)}>{labels[index]}</button>)}
 </div>
}

export function CopyMaterial({code}:{code:string}){
 const [state,setState]=useState<'idle'|'copied'|'select'>('idle')
 const text=useRef<HTMLSpanElement>(null)
 const timer=useRef<number>(undefined)
 useEffect(()=>()=>window.clearTimeout(timer.current),[])
 const label=tr('复制物料号','Copy material code')
 async function copy(){
  const node=text.current
  if(!node)return
  try {
   await navigator.clipboard.writeText(code)
   if(!node.isConnected)return
   setState('copied')
  }catch{
   if(!node.isConnected)return
   const range=document.createRange()
   range.selectNodeContents(node)
   const selection=window.getSelection()
   selection?.removeAllRanges()
   selection?.addRange(range)
   setState('select')
  }
  window.clearTimeout(timer.current)
  timer.current=window.setTimeout(()=>setState('idle'),2200)
 }
 return <div className="material-copy">
  <span className="material-code-value" ref={text}>{code}</span>
  <button type="button" aria-label={label} title={label} onClick={copy}>
   {state==='copied'?<Check size={14}/>:<Copy size={14}/>}
  </button>
  <span role="status">{state==='copied'?tr('已复制','Copied'):state==='select'?tr('请手动复制','Copy manually'):''}</span>
 </div>
}
