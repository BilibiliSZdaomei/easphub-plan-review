import {systemMessage,systemText} from './i18n'
import {createPortal} from 'react-dom'
import {useEffect,useLayoutEffect,useRef,ReactNode} from 'react'
import {X,Inbox,CheckCircle2,AlertCircle} from 'lucide-react'
import {labels} from './api'
import {allowMotion,playMotion} from './motion'
import './modal-feedback.css'
export function Badge({value,label}:{value:string;label?:string}){return <span className={'badge '+value.toLowerCase()}>{label||labels[value]||value}</span>}
export {Busy} from './BrandLoading'
export function Empty({title,children}:{title:string;children?:ReactNode}){return <div className="empty"><Inbox size={34} strokeWidth={1.3}/><h3>{title}</h3>{children}</div>}
// Keep native close, save and focus restoration synchronous. Only the shade fades
// after dismissal. A replacement or nested dialog already owns the background.
let leavingShade: Animation | undefined
function revealWorkspace(){
 if(!allowMotion() || document.querySelector('.ui-dialog-layer[open]')) return
 leavingShade?.cancel()
 const shade=document.createElement('div')
 shade.className='dialog-departure'
 shade.setAttribute('aria-hidden','true')
 document.body.append(shade)
 const fade=playMotion(shade,[{opacity:1},{opacity:0}],{duration:135,easing:'ease-out'})
 if(!fade){shade.remove();return}
 leavingShade=fade
 const clear=()=>{
  shade.remove()
  if(leavingShade===fade)leavingShade=undefined
 }
 fade.finished.then(clear,clear)
}

// Moving straight to another material replaces the keyed drawer in one commit.
let previousPosition:number|undefined
export function DialogLayer({title,children,onClose,drawer=false,position}:{title:string;children:ReactNode;onClose:()=>void;drawer?:boolean;position?:number}){
 const ref=useRef<HTMLDialogElement>(null)
 const index=useRef(position)
 const press=useRef<{id:number;x:number;y:number}|null>(null)
 const backdropClick=useRef(false)
 useLayoutEffect(()=>{index.current=position},[position])
 useLayoutEffect(()=>{
  const element=ref.current!
  leavingShade?.cancel()
  if(drawer&&previousPosition!==undefined&&index.current!==undefined){
   element.dataset.replacing=index.current<previousPosition?'previous':'next'
  }
  element.showModal()
  return ()=>{
   element.close()
   if(drawer)previousPosition=index.current
   queueMicrotask(()=>{
    if(drawer)previousPosition=undefined
    revealWorkspace()
   })
  }
 },[drawer])
 return createPortal(<dialog ref={ref} role="dialog" aria-modal="true" aria-label={title}
  className={'ui-dialog-layer '+(drawer?'drawer-backdrop':'modal-backdrop')}
  onCancel={event=>{event.preventDefault();event.stopPropagation();onClose()}}
  onKeyDown={event=>{
   if(event.key==='Enter'&&(event.nativeEvent.isComposing||event.nativeEvent.keyCode===229)){event.preventDefault();return}
   if(event.key==='Escape'&&(event.repeat||event.nativeEvent.isComposing)){event.preventDefault();return}
   if(event.key!=='Tab'||event.defaultPrevented)return
   const nodes=Array.from(event.currentTarget.querySelectorAll<HTMLElement>('button,input,select,textarea,summary,a[href],[tabindex]'))
    .filter(el=>el.tabIndex>=0&&!el.matches(':disabled')&&!el.closest('[inert]')&&el.getClientRects().length)
   const first=nodes[0],last=nodes.at(-1)
   if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}
   else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}
  }}
  onPointerDown={event=>{
   backdropClick.current=false
   press.current=event.target===event.currentTarget&&event.button===0&&event.isPrimary
    ?{id:event.pointerId,x:event.clientX,y:event.clientY}:null
  }}
  onPointerUp={event=>{
   const start=press.current
   backdropClick.current=!!start&&start.id===event.pointerId&&event.target===event.currentTarget
    &&Math.hypot(event.clientX-start.x,event.clientY-start.y)<6
   press.current=null
  }}
  onPointerCancel={()=>{press.current=null;backdropClick.current=false}}
  onClick={event=>{
   if(backdropClick.current&&event.target===event.currentTarget)onClose()
   backdropClick.current=false
  }}>{children}</dialog>,document.body)
}
export function useFormExit(dirty:boolean,busy:boolean,onClose:()=>void){
 useEffect(()=>{
  if(!dirty&&!busy)return
  const guard=(event:BeforeUnloadEvent)=>{event.preventDefault();event.returnValue=''}
  window.addEventListener('beforeunload',guard)
  return()=>window.removeEventListener('beforeunload',guard)
 },[dirty,busy])
 return ()=>{if(!busy&&(!dirty||window.confirm(systemText('放弃未保存的修改？'))))onClose()}
}
export function Modal({title,children,onClose,wide=false,closeDisabled=false}:{title:string;children:ReactNode;onClose:()=>void;wide?:boolean;closeDisabled?:boolean}){
 const dismiss=()=>{if(!closeDisabled)onClose()}
 return <DialogLayer title={title} onClose={dismiss}><div className={'modal '+(wide?'wide':'')}><div className="modal-head"><h2>{title}</h2><button type="button" className="icon-button" aria-label={systemText("关闭")} disabled={closeDisabled} onClick={dismiss}><X size={20}/></button></div>{children}</div></DialogLayer>
}
export function Notice({message,tone='info',raw=false}:{message:string;tone?:string;raw?:boolean}){return <div role={tone==='error'?'alert':'status'} className={'notice '+tone}>{tone==='success'?<CheckCircle2 size={18}/>:<AlertCircle size={18}/>}<span>{raw?message:systemMessage(message)}</span></div>}
export function Stepper({current}:{current:number}){return <div className="stepper">{['导入计划','自审与说明','复审'].map((name,i)=><div className={i+1===current?'current':i+1<current?'done':''} key={name}><span>{i+1<current?'✓':'0'+(i+1)}</span><strong>{systemText(name)}</strong>{i<2&&<i className="step-arrow">→</i>}</div>)}</div>}
