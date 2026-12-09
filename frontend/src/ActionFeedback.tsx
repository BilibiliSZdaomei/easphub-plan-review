import {useEffect, useLayoutEffect, useRef, useState} from 'react'
import {createPortal} from 'react-dom'
import {CheckCircle2, Info, X} from 'lucide-react'
import {systemMessage, tr} from './i18n'
import './action-feedback.css'

export type FeedbackMessage = {id:number; text:string; tone:'success'|'info'}

export default function ActionFeedback({message, onDismiss}:{
  message:FeedbackMessage|null
  onDismiss:()=>void
}) {
  const [hovered,setHovered]=useState(false)
  const [focused,setFocused]=useState(false)
  const [hidden,setHidden]=useState(document.hidden)
  const [host,setHost]=useState<HTMLElement>(document.body)
  const previousFocus=useRef<HTMLElement|null>(null)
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
  useEffect(()=>{
    if(!message || hovered || focused || hidden)return
    const timer=window.setTimeout(onDismiss,5000)
    return ()=>window.clearTimeout(timer)
  },[message,hovered,focused,hidden,onDismiss])

  function dismiss(){
    if(focused && previousFocus.current?.isConnected)previousFocus.current.focus({preventScroll:true})
    setHovered(false);setFocused(false);onDismiss()
  }
  const text=message ? systemMessage(message.text) : ''
  return createPortal(<>
    <span className="feedback-announcement" role="status" aria-atomic="true">{message&&<span key={message.id}>{text}</span>}</span>
    {message&&<div className="toast action-feedback" data-tone={message.tone}
      onPointerEnter={event=>setHovered(event.pointerType==='mouse')} onPointerLeave={()=>setHovered(false)}>
      {message.tone==='success'?<CheckCircle2 size={17} aria-hidden="true"/>:<Info size={17} aria-hidden="true"/>}<span>{text}</span>
      <button className="icon-button" type="button" aria-label={tr('关闭操作提示','Dismiss notification')}
        onMouseDown={event=>event.preventDefault()}
        onFocus={event=>{previousFocus.current=event.relatedTarget instanceof HTMLElement?event.relatedTarget:null;setFocused(true)}}
        onBlur={()=>setFocused(false)} onClick={dismiss}><X size={15} aria-hidden="true"/></button>
    </div>}
  </>,host)
}
