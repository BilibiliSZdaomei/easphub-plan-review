import {useEffect, useRef, useState} from 'react'
import {Search, X} from 'lucide-react'
import {tr} from './i18n'

type Props={label:string;value:string;onChange:(value:string,typing?:boolean)=>void;onEnter?:()=>void;disabled?:boolean}

export default function SearchField({label,value,onChange,onEnter,disabled}:Props){
 const input=useRef<HTMLInputElement>(null)
 const [composing,setComposing]=useState<string|null>(null)
 useEffect(()=>{
  function focusSearch(event:KeyboardEvent){
   const field=input.current
   if(event.key!=='/'||event.defaultPrevented||event.repeat||event.isComposing||
      event.ctrlKey||event.metaKey||event.altKey||!field||field.disabled||!field.getClientRects().length)return
   if(document.querySelector('dialog[open],.app-shell.ea-sidebar-open,[role="dialog"]'))return
   if(event.target instanceof Element&&event.target.closest('input,textarea,select,[contenteditable],[role="textbox"],[role="combobox"],.column-filter'))return
   event.preventDefault()
   window.dispatchEvent(new Event('review-shortcut'))
   field.focus()
   field.select()
  }
  window.addEventListener('keydown',focusSearch)
  return ()=>window.removeEventListener('keydown',focusSearch)
 },[])
 function clear(){
  setComposing(null)
  input.current?.focus({preventScroll:true})
  onChange('')
 }
 return <div className="search query-field" role="search" onClick={event=>{
    if(event.target instanceof Element&&!event.target.closest('input,button'))input.current?.focus()
   }} onKeyDown={event=>{
    if(event.nativeEvent.isComposing||event.nativeEvent.keyCode===229)return
    if(event.key==='Enter'&&event.target===input.current&&onEnter){
     event.preventDefault()
     onEnter()
     return
    }
    if(event.key!=='Escape')return
    if(value){
     event.preventDefault()
     event.stopPropagation()
     clear()
    }
   }}>
  <Search size={16} aria-hidden="true"/>
  <input ref={input} aria-label={label} aria-keyshortcuts="/" placeholder={label} value={composing??value}
    disabled={disabled} onCompositionStart={e=>setComposing(e.currentTarget.value)}
    onCompositionEnd={e=>{
     setComposing(null)
     if(e.currentTarget.value!==value)onChange(e.currentTarget.value)
    }}
    onChange={e=>{
     const input=e.nativeEvent as InputEvent
     if(input.isComposing){setComposing(e.target.value);return}
     setComposing(null)
     onChange(e.target.value,['insertText','deleteContentForward','deleteContentBackward'].includes(input.inputType))
    }}/>
  {value?<button type="button" className="query-clear" disabled={disabled} aria-label={tr('清空搜索','Clear search')}
    title={tr('清空搜索 (Esc)','Clear search (Esc)')} onMouseDown={e=>e.preventDefault()} onClick={clear}>
    <X size={14} aria-hidden="true"/>
  </button>:<kbd aria-hidden="true">/</kbd>}
 </div>
}
