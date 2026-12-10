import {useEffect,useRef,useState} from 'react'
import {RefreshCw,TriangleAlert} from 'lucide-react'
import {tr} from './i18n'
import './refresh-button.css'

export type RefreshResult='success'|'error'|'superseded'
type Phase='idle'|'pending'|'success'|'error'
const turnMs=700

export default function RefreshButton({label,onRefresh,pending=false,disabled=false,className='secondary compact',size=16}:{
  label:string;onRefresh:()=>Promise<RefreshResult>;pending?:boolean;disabled?:boolean;className?:string;size?:number
}){
  const [phase,setPhase]=useState<Phase>('idle')
  const running=useRef(false),generation=useRef(0)
  const glyph=useRef<HTMLSpanElement>(null)
  const rotation=useRef<Animation|null>(null)
  useEffect(()=>{
    const motion=window.matchMedia('(prefers-reduced-motion: reduce)')
    function cancelTurn(){rotation.current?.cancel();rotation.current=null}
    function checkVisibility(){if(document.hidden||motion.matches)cancelTurn()}
    document.addEventListener('visibilitychange',checkVisibility)
    motion.addEventListener('change',checkVisibility)
    return ()=>{
      generation.current++;cancelTurn()
      document.removeEventListener('visibilitychange',checkVisibility)
      motion.removeEventListener('change',checkVisibility)
    }
  },[])
  useEffect(()=>{
    if(phase!=='success'&&phase!=='error')return
    const timer=window.setTimeout(()=>setPhase('idle'),1400)
    return ()=>window.clearTimeout(timer)
  },[phase])
  async function activate(){
    if(disabled||pending||running.current)return
    const id=++generation.current
    running.current=true;setPhase('pending')
    rotation.current?.cancel()
    rotation.current=null
    if(!document.hidden&&!window.matchMedia('(prefers-reduced-motion: reduce)').matches){
      rotation.current=glyph.current?.animate?.(
        [{transform:'rotate(0turn)'},{transform:'rotate(1turn)'}],
        {duration:turnMs,iterations:Infinity,easing:'linear'}
      )??null
    }
    let result:RefreshResult
    try{
      result=await onRefresh()
    }catch{
      result='error'
    }
    if(id!==generation.current)return
    const turn=rotation.current
    running.current=false
    setPhase(result==='superseded'?'idle':result)
    if(turn&&result==='success'){
      // The glyph can finish its turn while the refreshed controls are already usable.
      const elapsed=Number(turn.currentTime??0)
      turn.effect?.updateTiming({iterations:Math.max(1,Math.ceil(elapsed/turnMs))})
      void turn.finished.then(()=>{if(rotation.current===turn){turn.cancel();rotation.current=null}},()=>{})
    }else{
      turn?.cancel()
      rotation.current=null
    }
  }
  const state=pending?'pending':phase
  const Icon=state==='error'?TriangleAlert:RefreshCw
  const status=(value:Phase)=>value==='pending'?tr('正在刷新','Refreshing'):value==='success'?tr('已刷新','Refreshed'):
    value==='error'?tr('刷新失败，可重试','Refresh failed. Try again.'):''
  return <><button type="button" className={className+' refresh-control'} data-refresh-state={state}
    aria-label={label} title={state==='idle'?label:label+' · '+status(state)} aria-busy={state==='pending'}
    disabled={disabled} aria-disabled={disabled||state==='pending'} onClick={activate}>
    <span ref={glyph} className="refresh-glyph" data-auto-pending={pending&&phase!=='pending'||undefined}>
      <Icon size={size} aria-hidden="true"/>
    </span>
  </button><span className="refresh-announcement" role="status" aria-atomic="true">{phase!=='idle'&&label+' · '+status(phase)}</span></>
}
