import {useEffect,useRef,useState,type MouseEvent,type ReactNode} from 'react'
import {Check,Download,LoaderCircle} from 'lucide-react'
import {systemMessage,tr} from './i18n'
import './review-feedback.css'
import {fetchTemplate} from './templateDownload'

function responseName(header:string,fallback:string){
 const encoded=/filename\*=UTF-8''([^;]+)/i.exec(header)?.[1]
 if(encoded){try{return decodeURIComponent(encoded)}catch{/* Try the plain filename. */}}
 return /filename=(?:"([^"]+)"|([^;]+))/i.exec(header)?.slice(1).find(Boolean)?.trim()||fallback
}

async function checkedName(response:Response,fallback:string){
 const disposition=response.headers.get('Content-Disposition')||''
 if(!response.ok||(!disposition&&response.headers.get('Content-Type')?.includes('text/html'))){
  const details=await response.json().catch(()=>null)
  throw new Error(typeof details?.detail==='string'?systemMessage(details.detail):tr('下载失败，请重试','Download failed. Try again.'))
 }
 return responseName(disposition,fallback)
}

function save(blob:Blob,name:string){
 const objectUrl=URL.createObjectURL(blob)
 const link=document.createElement('a')
 link.href=objectUrl;link.download=name
 document.body.append(link)
 try{link.click()}finally{link.remove();window.setTimeout(()=>URL.revokeObjectURL(objectUrl),30000)}
}

export async function downloadFile(url:string,fallback:string){
 const target=new URL(url,location.href)
 if(target.origin===location.origin && /\/jobs\/[^/]+\/download$/.test(target.pathname)){
  const result=await fetchTemplate(url,()=>{},response=>checkedName(response,fallback))
  if(result)save(result.blob,result.name)
  return
 }
 const response=await fetch(url,{credentials:'same-origin'})
 const name=await checkedName(response,fallback)
 save(await response.blob(),name)
}

function message(value:number|'preparing'|'restoring'|'retry'){
 if(value==='preparing')return tr('准备模板…','Preparing…')
 if(value==='restoring')return tr('正在生成 Excel…','Building Excel…')
 if(value==='retry')return tr('切换普通下载…','Retrying download…')
 return tr('下载 '+value+'%','Downloading '+value+'%')
}

export default function FileDownloadLink({href,filename,className,title,children,iconSize=15,template=false}:{
 href?:string;filename:string;className?:string;title?:string;children:ReactNode;iconSize?:number;template?:boolean
}){
 const active=useRef(false)
 const [progress,setProgress]=useState('')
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
  try{
   if(template){
    const result=await fetchTemplate(href,value=>setProgress(message(value)),response=>checkedName(response,filename))
    if(!result){setState('idle');return}
    save(result.blob,result.name)
   }else await downloadFile(href,filename)
   setState('sent')
  }
  catch(e){setState('idle');setError(e instanceof Error?e.message:tr('下载失败，请重试','Download failed. Try again.'))}
  finally{active.current=false}
 }
 const waiting=tr('正在下载…','Downloading…'),sent=tr('已发起下载','Download started')
 return <><a href={href} download className={className} onClick={handleClick} aria-busy={state==='loading'||undefined}
  aria-disabled={!href||state==='loading'||undefined} title={state==='sent'?sent:title}>
  {state==='loading'?<LoaderCircle className="file-download-spinner" size={iconSize} aria-hidden="true"/>:
   state==='sent'?<Check size={iconSize} aria-hidden="true"/>:<Download size={iconSize} aria-hidden="true"/>}
  {template&&state==='loading'?progress:children}</a>
  <span className="review-sr-only" role="status">{state==='loading'?waiting:state==='sent'?sent:''}</span>
  {error&&<span className="file-download-error" role="alert">{error}</span>}
 </>
}
