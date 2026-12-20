import {getLanguage,localizedLabels,systemText,tr} from './i18n'
export const APP_BASE=import.meta.env.BASE_URL.replace(/\/$/,'')
export const BASE=APP_BASE+'/api/v1'
let csrf=''
export function setCsrf(token:string){csrf=token}
export function sessionCsrf(){return csrf}
export async function api<T=any>(path:string,body?:unknown,method?:string,operationKey?:string,signal?:AbortSignal):Promise<T>{
  const verb=method || (body===undefined?'GET':'POST')
  const headers:Record<string,string>={'X-CSRF-Token':csrf}
  if(verb!=='GET')headers['Idempotency-Key']=operationKey??crypto.randomUUID()
  if(body!==undefined && !(body instanceof FormData))headers['Content-Type']='application/json'
  const response=await fetch(BASE+path,{method:verb,signal,credentials:'same-origin',headers,body:body===undefined?undefined:body instanceof FormData?body:JSON.stringify(body)})
    .catch(cause=>{
      if(signal?.aborted||!(cause instanceof TypeError))throw cause
      throw new Error(tr('网络连接中断，请恢复连接后核对操作结果。','Connection lost. Check the result when back online.'))
    })
  return readResponse<T>(response,signal)
}

export async function postImport(body:FormData, progress:(percent:number)=>void,operationKey:string=crypto.randomUUID()){
  const response = await new Promise<Response>((resolve,reject)=>{
    const upload = new XMLHttpRequest()
    upload.open('POST',BASE+'/imports')
    upload.setRequestHeader('X-CSRF-Token',csrf)
    upload.setRequestHeader('Idempotency-Key',operationKey)
    upload.upload.onprogress = event => {
      if(event.lengthComputable && event.total)progress(Math.floor(event.loaded*100/event.total))
    }
    upload.onerror = upload.onabort = upload.ontimeout = () => reject(new Error(
      tr('上传中断，请刷新后重试。','Upload interrupted. Refresh and retry.')))
    upload.onload = () => {
      if(upload.status < 200 || upload.status > 599){
        reject(new Error(tr('上传中断，请刷新后重试。','Upload interrupted. Refresh and retry.')))
        return
      }
      resolve(new Response([204,205,304].includes(upload.status)?null:upload.responseText,{status:upload.status}))
    }
    upload.send(body)
  })
  return readResponse<{id:string}>(response)
}

async function readResponse<T>(response:Response,signal?:AbortSignal):Promise<T>{
  let data
  try{
    data=await response.json()
  }catch(cause){
    if(signal?.aborted)throw cause
    // A proxy login page or a truncated JSON response is not a write receipt.
    const message=tr('服务器返回的内容不完整，请重新读取并核对结果。','Incomplete server response. Reload the data and check the result.')
    throw Object.assign(new Error(message),{status:response.status})
  }
  if(!response.ok){
    const detail=data?.detail
    let message=typeof detail==='string'?detail:detail?.message || '操作未完成，请稍后重试'
    if(Array.isArray(detail?.issues)&&typeof detail.issues[0]==='string')message+='：'+detail.issues.slice(0,3).join('；')
    const error=new Error(message) as Error & {detail:any;status:number};error.detail=detail;error.status=response.status;throw error
  }
  return data as T
}
export async function waitJob(id:string,onState?:(state:any)=>void,_kind:'import'|'export'='import'){
  const until=Date.now()+180000
  for(let i=0;Date.now()<until;i++){
    const j=await api('/jobs/'+id);onState?.(j)
    if(j.state==='FAILED')throw new Error(j.error || '文件处理失败')
    if(j.state==='DONE')return j
    const delay=i<5?400:i<18?750:Math.min(4000,1000+(i-18)*250)
    await new Promise(r=>setTimeout(r,delay+Math.random()*100))
  }
  throw new Error('仍在处理，可在计划的「文件任务」中查看进度')
}
export const completedStates = ['APPROVED','PARTIALLY_APPROVED','REJECTED']
export const labels=localizedLabels({DRAFT:'草稿',SUBMITTED:'待复审',IN_REVIEW:'复审中',RETURNED:'已退回',APPROVED:'已通过',PARTIALLY_APPROVED:'历史结案（旧规则）',REJECTED:'不批准',VOID:'已作废',WITHIN:'合理',VERIFY:'待核实',BELOW:'偏少',ABOVE:'偏多',ERROR:'数据错误',WARNING:'需关注',VALID:'有效',PENDING:'待补数据',MANUAL:'人工判断',EXEMPT:'免数量审核',UNAVAILABLE:'无法计算',NOT_APPLICABLE:'不适用',BATCH_APPROVED:'整批通过',EXCEPTION_APPROVED:'例外批准'})
export function planStateLabel(state:string){
 if(state==='RELEASED_WITH_RETURNS')return getLanguage()==='en'?'Released with returns':'已放行并退回'
 if(state==='APPROVED')return systemText('整单通过')
 if(state==='REJECTED')return systemText('整单不批准')
 return labels[state]||state
}
export const flagLabels=localizedLabels({NO_FLEET:'没有装车量，建议核实后备货',AIR:'需确认空运',COLLISION:'分类重叠',MISSING_RATE:'缺更换率',NO_SEA_RANGE:'仅减海运无法达标',ABC_MISSING:'分类缺失',MANUAL:'市场需求判断'})
export const reasonLabels=new Map([
  ['市场需求变化','预计用量有变化'],
  ['已确认特殊订单','已有订单要交付'],
  ['补货节奏','配合船期或到货时间'],
  ['特殊物料','备件有特殊备货要求'],
  ['数据口径说明','库存或销量需要说明'],
  ['其他','其他原因'],
])
export function reasonLabel(code:string){return reasonLabels.has(code)?systemText(reasonLabels.get(code)!):code}
const tableNumbers={
  'zh-CN':new Intl.NumberFormat('zh-CN',{maximumFractionDigits:3}),
  en:new Intl.NumberFormat('en',{maximumFractionDigits:3})
}
export function fmt(v:unknown){if(v===null||v===undefined||v==='')return '—';const n=Number(v);return Number.isFinite(n)?tableNumbers[getLanguage()].format(n):String(v)}
export function date(v:string){return v?new Date(v).toLocaleString(getLanguage()==='en'?'en-GB':'zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'—'}
export function formatReviewTime(v:string){return new Date(v).toLocaleString(getLanguage()==='en'?'en-GB':'zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})}

export function localDay(v:string){const d=new Date(v);return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0')}
