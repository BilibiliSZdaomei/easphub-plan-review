import {useEffect, useLayoutEffect, useRef, useState} from 'react'
import {createPortal} from 'react-dom'
import {CheckCircle2, Info, X} from 'lucide-react'
import {systemMessage, tr} from './i18n'
import {allowMotion} from './motion'
import {playApprovalConfetti,type ApprovalSide} from './approvalConfetti'
import './action-feedback.css'

type ApprovalReceipt = {side:ApprovalSide; planTitle?:string}
export type FeedbackMessage = {id:number; text:string; tone:'success'|'info'; celebration?:ApprovalReceipt}
export type Notify = (text:string, tone?:FeedbackMessage['tone'], celebration?:ApprovalReceipt)=>void
const dwell=5000

export default function ActionFeedback({message, onDismiss}:{
  message:FeedbackMessage|null
  onDismiss:()=>void
}) {
  useEffect(()=>{
    if(message?.celebration) return playApprovalConfetti(message.celebration.side)
  },[message])
  const [hovered,setHovered]=useState(false)
  const [focused,setFocused]=useState(false)
  const [hidden,setHidden]=useState(document.hidden)
  const [host,setHost]=useState<HTMLElement>(document.body)
  const previousFocus=useRef<HTMLElement|null>(null)
  const track=useRef<HTMLSpanElement>(null)
  const remaining=useRef(dwell)
  useLayoutEffect(()=>{
    // Saved-and-next can replace the material drawer while its receipt is visible.
    function syncLayer(){
      const layers=document.querySelectorAll<HTMLDialogElement>('body > dialog.ui-dialog-layer[open]')
      setHost(layers[layers.length-1]??document.body)
    }
    syncLayer()
    const observer=new MutationObserver(syncLayer)
    observer.observe(document.body,{childList:true})
    return ()=>observer.disconnect()
  },[])
  useEffect(()=>{setFocused(false);setHovered(false);previousFocus.current=null},[host])
  useEffect(()=>{
    const sync=()=>setHidden(document.hidden)
    document.addEventListener('visibilitychange',sync)
    return ()=>document.removeEventListener('visibilitychange',sync)
  },[])
  const paused=hovered||focused||hidden
  useLayoutEffect(()=>{remaining.current=dwell},[message])
  useLayoutEffect(()=>{
    if(!message||!track.current)return
    const node=track.current
    const ms=remaining.current
    const start='scaleX('+(ms/dwell)+')'
    node.style.transform=start
    if(paused)return
    const shown=performance.now()
    const progress=allowMotion()?node.animate([{transform:start},{transform:'scaleX(0)'}],{duration:ms,fill:'forwards'}):null
    const timer=window.setTimeout(onDismiss,ms)
    return ()=>{
      remaining.current=Math.max(0,ms-performance.now()+shown)
      window.clearTimeout(timer)
      progress?.cancel()
    }
  },[message,paused,onDismiss,host])

  function dismiss(){
    if(focused && previousFocus.current?.isConnected)previousFocus.current.focus({preventScroll:true})
    setHovered(false);setFocused(false);onDismiss()
  }
  const text=message ? systemMessage(message.text) : ''
  const planTitle=message?.celebration?.planTitle
  return createPortal(<>
    <span className="feedback-announcement" role="status" aria-atomic="true">{message&&<span key={message.id}>{text}{planTitle && ' · ' + planTitle}</span>}</span>
    {message&&<div className="toast action-feedback" data-tone={message.tone} data-celebration={message.celebration?.side} data-paused={paused}
      onPointerEnter={event=>setHovered(event.pointerType==='mouse')} onPointerLeave={()=>setHovered(false)}>
      {message.tone==='success'?<CheckCircle2 key={message.id} size={17} aria-hidden="true"/>:<Info size={17} aria-hidden="true"/>}
      <span className="feedback-copy">{text}{planTitle&&<small title={planTitle}>{planTitle}</small>}</span>
      <button className="icon-button" type="button" aria-label={tr('关闭操作提示','Dismiss notification')}
        onMouseDown={event=>event.preventDefault()}
        onFocus={event=>{previousFocus.current=event.relatedTarget instanceof HTMLElement?event.relatedTarget:null;setFocused(true)}}
        onBlur={()=>setFocused(false)} onClick={dismiss}><X size={15} aria-hidden="true"/></button>
      <span ref={track} className="feedback-remaining" aria-hidden="true"/>
    </div>}
  </>,host)
}
