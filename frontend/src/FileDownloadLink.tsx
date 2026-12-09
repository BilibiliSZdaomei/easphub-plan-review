import {useEffect,useRef,useState,type MouseEvent,type ReactNode} from 'react'
import {Check,Download,LoaderCircle} from 'lucide-react'
import {systemMessage,tr} from './i18n'
import './review-feedback.css'

function responseName(header:string,fallback:string){
 const encoded=/filename\*=UTF-8''([^;]+)/i.exec(header)?.[1]
 if(encoded){try{return decodeURIComponent(encoded)}catch{/* Try the plain filename. */}}
 return /filename=(?:"([^"]+)"|([^;]+))/i.exec(header)?.slice(1).find(Boolean)?.trim()||fallback
}

export async function downloadFile(url:string,fallback:string){
 const response=await fetch(url,{credentials:'same-origin'})
 const disposition=response.headers.get('Content-Disposition')||''
 if(!response.ok||(!disposition&&response.headers.get('Content-Type')?.includes('text/html'))){
  const details=await response.json().catch(()=>null)
  throw new Error(typeof details?.detail==='string'?systemMessage(details.detail):tr('下载失败，请重试','Download failed. Try again.'))
 }
 const objectUrl=URL.createObjectURL(await response.blob())
 const link=document.createElement('a')
 link.href=objectUrl;link.download=responseName(disposition,fallback)
 document.body.append(link)
 try{link.click()}finally{link.remove();window.setTimeout(()=>URL.revokeObjectURL(objectUrl),30000)}
}

export default function FileDownloadLink({href,filename,className,title,children,iconSize=15}:{
 href?:string;filename:string;className?:string;title?:string;children:ReactNode;iconSize?:number
}){
 const active=useRef(false)
 const [state,setState]=useState<'idle'|'loading'|'sent'>('idle'),[error,setError]=useState('')
 useEffect(()=>{
  if(state!=='sent')return
  const timer=window.setTimeout(()=>setState('idle'),1800)
  return()=>window.clearTimeout(timer)
 },[state])
 async function handleClick(event:MouseEvent<HTMLAnchorElement>){
  if(!href||active.current){event.preventDefault();return}
  if(event.ctrlKey||event.metaKey||event.shiftKey||event.altKey||event.button!==0)return
  event.preventDefault();active.current=true;setState('loading');setError('')
  try{await downloadFile(href,filename);setState('sent')}
  catch(e){setState('idle');setError(e instanceof Error?e.message:tr('下载失败，请重试','Download failed. Try again.'))}
  finally{active.current=false}
 }
 const waiting=tr('正在下载…','Downloading…'),sent=tr('已发起下载','Download started')
 return <><a href={href} download className={className} onClick={handleClick} aria-busy={state==='loading'||undefined}
  aria-disabled={!href||state==='loading'||undefined} title={state==='sent'?sent:title}>
  {state==='loading'?<LoaderCircle className="file-download-spinner" size={iconSize} aria-hidden="true"/>:
   state==='sent'?<Check size={iconSize} aria-hidden="true"/>:<Download size={iconSize} aria-hidden="true"/>}
  {children}</a>
  <span className="review-sr-only" role="status">{state==='loading'?waiting:state==='sent'?sent:''}</span>
  {error&&<span className="file-download-error" role="alert">{error}</span>}
 </>
}
