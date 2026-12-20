import type {Catalog} from './templateArchive'

type Progress=(progress:number|'preparing'|'restoring'|'retry')=>void
type Result={file:Blob,catalog:Catalog}
const media='application/vnd.easphub.plan-template-v1'
let catalog:Catalog|undefined
let session=0
export function clearTemplateCache(){
  session++
  catalog=undefined
}

export function uploadCacheWriter(){
  const current=session
  return (value:Catalog)=>{if(current===session)catalog=value}
}

function canRestore(){
  // Loopback can deliver the whole XLSX faster than re-compressing it in a worker.
  if(['127.0.0.1','localhost','[::1]'].includes(location.hostname))return false
  if(!globalThis.Worker)return false
  try{
    new CompressionStream('gzip')
    new DecompressionStream('gzip')
    return true
  }catch{return false}
}

async function receive(response:Response,progress:Progress){
  const total=Number(response.headers.get('Content-Length'))
  if(!response.body||!total||response.headers.has('Content-Encoding'))return response.blob()
  const reader=response.body.getReader()
  const parts:BlobPart[]=[]
  let received=0,last=-1
  for(;;){
    const {value,done}=await reader.read()
    if(done)break
    received+=value.byteLength
    parts.push(value)
    const percent=Math.min(100,Math.floor(received*100/total))
    if(percent!==last){last=percent;progress(percent)}
  }
  if(received!==total)throw new Error('Incomplete file')
  return new Blob(parts,{type:response.headers.get('Content-Type')||''})
}

async function restore(bytes:ArrayBuffer, cache?:Catalog){
  const worker=new Worker(new URL('./templateWorker.ts',import.meta.url),{type:'module'})
  let timer:number|undefined
  try{
    return await new Promise<Result>((resolve,reject)=>{
      timer=window.setTimeout(()=>reject(new Error('Template restore timeout')),30000)
      worker.onmessage=({data})=>data?.file instanceof Blob?resolve(data):reject(new Error('Invalid template'))
      worker.onmessageerror=worker.onerror=()=>reject(new Error('Template worker unavailable'))
      worker.postMessage({bytes,cache},[bytes])
    })
  }finally{clearTimeout(timer);worker.terminate()}
}

export async function fetchTemplate(url:string,progress:Progress,check:(response:Response)=>Promise<string>){
  const current=session
  const headers:Record<string,string>={}
  const saved=catalog
  if(canRestore()){
    headers['X-Plan-Template']='2'
    if(saved)headers['X-Plan-Catalog']=saved.key
  }
  progress('preparing')
  // Always ask the server to authorize and render the requested version and month.
  const response=await fetch(url,{credentials:'same-origin',headers})
  const name=await check(response)
  const blob=await receive(response,progress)
  if(current!==session)return
  if(!blob.type.startsWith(media))return {name,blob}
  progress('restoring')
  try{
    const {file,catalog:latest}=await restore(await blob.arrayBuffer(),saved)
    if(current!==session)return
    catalog=latest
    return {name,blob:file}
  }catch{
    if(current!==session)return
    catalog=undefined
    progress('retry')
    const plain=await fetch(url,{credentials:'same-origin'})
    const filename=await check(plain)
    const file=await receive(plain,progress)
    if(current!==session)return
    if(file.type.startsWith(media))throw new Error('Invalid template')
    return {name:filename,blob:file}
  }
}
