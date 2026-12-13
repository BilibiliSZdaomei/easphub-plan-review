import {useEffect,useRef,useState} from 'react'
import {ArrowRight,ChevronDown,ChevronLeft,ChevronRight,Search} from 'lucide-react'
import {api,BASE,formatReviewTime,labels} from './api'
import {getLanguage,systemText,tr} from './i18n'
import {describe} from './VersionChanges'
import {Notice} from './ui'
import type {Handoff} from './plan/workflow'
import {recordedActor,type RecordedActorLabel} from './roles'
import FileDownloadLink from './FileDownloadLink'
import './review-records.css'

type Change={field:string;label?:string;before:unknown;after:unknown;before_known?:boolean;after_known?:boolean}
type Operation={event_id:string;operation?:string;at:string;actor:string;actor_display?:RecordedActorLabel;action:string;version_no:number;material_code?:string;material_name?:string;row_id?:string;scope:'material'|'plan';changes:Change[];note?:string;recipient?:string;recipient_display?:RecordedActorLabel;status?:string;affected_count?:number|null;matched_count?:number;material_count?:number}
type Page={items:Operation[];total:number;page:number;page_size:number;legacy_partial:boolean;ambiguous_handoff?:boolean;transfers?:Handoff[]}

export function HandoffTimingNote(){
 return <p className="trail-legacy">{tr('有些旧操作与交接时间完全相同，先后顺序无法确认，已从本次交接明细中略去。','Some older entries share the handoff timestamp. Their order is unknown, so they are omitted from this handoff.')}</p>
}

export function TrailDownload({version,code='',handoff=''}:{version:string;code?:string;handoff?:string}){
 const params=new URLSearchParams({lang:getLanguage()})
 if(code)params.set('material_code',code)
 if(handoff)params.set('handoff',handoff)
 const label=code?tr('导出该物料记录','Export material history'):handoff?tr('导出交接明细','Export handoff details'):tr('导出完整明细','Export full details')
 return <FileDownloadLink className="secondary compact record-download" filename="Activity.xlsx" href={BASE+'/versions/'+version+'/material-trail.xlsx?'+params}
  title={tr('导出所选范围的全部记录，包含所有分页和搜索结果以外的记录','Export every record in this scope across all pages, including records outside the search results')}>{label}</FileDownloadLink>
}

function changeValue(change:Change,side:'before'|'after'){
 const known=side==='before'?change.before_known:change.after_known
 if(known===false)return tr('未记录','Not recorded')
 const value=change[side]
 if(value==null||value==='')return tr('空','Empty')
 return describe(value,change.field.split('.').at(-1)||change.field)
}

const fieldOverrides:Record<string,[string,string]>={
 draft_version_id:['退回草稿版本','Returned draft version'], adjustment:['最近一次调整','Last adjustment'],
 previous_decision:['上版复审意见','Previous decision'], submission_override:['提交确认','Submission confirmation'],
 return_requested:['需修改','Revision requested'], return_reason:['退回原因','Return reason'],
}
function fieldName(change:Change){
 const override=fieldOverrides[change.field]
 if(override)return tr(...override)
 const label=change.label||change.field
 const translated=systemText(label)
 if(getLanguage()!=='en'||translated!==label)return translated
 const prefix:Record<string,string>={decision:'Review',previous_decision:'Previous review',result:'Calculation',basis:'Basis'}
 const [section,...rest]=change.field.split('.')
 const key=rest.join(' · ')||section
 const name=key.replaceAll('_',' ')
 return [prefix[section], name.charAt(0).toUpperCase()+name.slice(1)].filter(Boolean).join(' · ')
}

const keyFields=['input.sea_plan_qty','input.air_plan_qty','decision.status','return_requested','input.on_hand_qty','input.open_order_net_qty','input.reason']
function ChangeValues({changes}:{changes:Change[]}){
 return <dl>{changes.map(c=><div key={c.field}><dt>{fieldName(c)}</dt>
  <dd><span><span className="review-sr-only">{tr('修改前','Before')} </span>{changeValue(c,'before')}</span>
  <ArrowRight size={12} aria-hidden="true"/><span><span className="review-sr-only">{tr('修改后','After')} </span>{changeValue(c,'after')}</span></dd></div>)}</dl>
}
function Changes({changes}:{changes:Change[]}){
 const [shown,setShown]=useState(0)
 if(!changes.length)return null
 const primary=changes.length<=2?changes:keyFields.map(key=>changes.find(c=>c.field===key)).filter((c):c is Change=>!!c).slice(0,2)
 const rest=changes.filter(c=>!primary.includes(c))
 const more=rest.length-shown
 return <div className="trail-changes">
  {primary.length>0&&<ChangeValues changes={primary}/>}
  {rest.length>0&&<button className="trail-disclosure" type="button" aria-expanded={shown>0} onClick={()=>setShown(shown?0:25)}>
   {shown?tr('收起变更','Hide additional changes'):tr('展开 '+rest.length+' 项变更','Show '+rest.length+' additional changes')}
  </button>}
  {shown>0&&<><ChangeValues changes={rest.slice(0,shown)}/>
   {more>0&&<button type="button" className="text-button" onClick={()=>setShown(n=>n+25)}>{tr('再显示 '+Math.min(25,more)+' 项（剩余 '+more+'）','Show '+Math.min(25,more)+' more ('+more+' remaining)')}</button>}</>}
 </div>
}

type MaterialLinkHandler=(code:string)=>void
type HandoffHandler=(id:string,versionNo:number)=>void

function MaterialLink({item,onMaterial}:{item:Operation;onMaterial?:MaterialLinkHandler}){
 const code=item.material_code
 return <span className="trail-material">{code&&onMaterial
  ?<button type="button" className="text-button" onClick={()=>onMaterial(code)}>{code}</button>
  :code||item.row_id} {item.material_name}</span>
}
function EventMaterials({version,eventId,handoff,query,onMaterial}:{
 version:string;eventId:string;handoff:string;query:string;onMaterial?:MaterialLinkHandler
}){
 const [page,setPage]=useState(1),[retry,setRetry]=useState(0)
 const [data,setData]=useState<Page|null>(null),[error,setError]=useState('')
 useEffect(()=>{
  const controller=new AbortController()
  setData(null);setError('')
  const params=new URLSearchParams({event_id:eventId,page:String(page)})
  if(handoff)params.set('handoff',handoff)
  if(query)params.set('q',query)
  api<Page>('/versions/'+version+'/material-trail?'+params,undefined,'GET',undefined,controller.signal)
   .then(result=>{if(!controller.signal.aborted)setData(result)})
   .catch(err=>{if(!controller.signal.aborted)setError(err.message)})
  return()=>controller.abort()
 },[version,eventId,handoff,query,page,retry])
 const pages=data?Math.ceil(data.total/data.page_size):0
 return <div className="trail-members" role="group" aria-label={tr('涉及物料','Affected materials')} aria-busy={!error&&!data}>
  {error?<><Notice tone="error" message={error}/><button type="button" className="text-button" onClick={()=>setRetry(n=>n+1)}>{tr('重试','Retry')}</button></>:
   !data?<span role="status">{systemText('正在读取…')}</span>:
   <>{pages>1&&<div className="trail-members-pager"><span>{data.page} / {pages}</span>
    <button type="button" className="icon-button" disabled={data.page<=1} aria-label={tr('上一页物料','Previous materials')} onClick={()=>setPage(data.page-1)}><ChevronLeft size={15}/></button>
    <button type="button" className="icon-button" disabled={data.page>=pages} aria-label={tr('下一页物料','Next materials')} onClick={()=>setPage(data.page+1)}><ChevronRight size={15}/></button></div>}
    <ul>{data.items.map((item,i)=><li key={item.row_id||item.material_code||i}><MaterialLink item={item} onMaterial={onMaterial}/>
     {item.status&&<span className={'ledger-decision '+item.status}>{labels[item.status]||systemText(item.status)}</span>}
     {item.note&&<p className="trail-note">{item.note}</p>}
     {!!item.changes?.length&&<details><summary>{tr('字段变更','Field changes')} · {item.changes.length}</summary><Changes changes={item.changes}/></details>}
    </li>)}</ul></>}
 </div>
}
function ActivityEntry({item:e,version,code,handoff,query,onMaterial,onHandoff}:{
 item:Operation;version:string;code:string;handoff:string;query:string;onMaterial?:MaterialLinkHandler;onHandoff?:HandoffHandler
}){
 const [expanded,setExpanded]=useState(false)
 const grouped=!code&&e.scope==='plan'
 const expandable=grouped&&!!e.material_count
 const count=e.affected_count??e.material_count
 const countLabel=tr(`涉及 ${count} 行物料`,`${count} material ${count===1?'line':'lines'}`)
 return <li>
  <div className="trail-event"><strong>{systemText(e.action)}</strong>{e.operation==='added'&&<span>{tr('新增物料','Material added')}</span>}{e.operation==='removed'&&<span>{tr('移除物料','Material removed')}</span>}{e.status&&<span className={'ledger-decision '+e.status}>{labels[e.status]||systemText(e.status)}</span>}<time dateTime={e.at}>{formatReviewTime(e.at)}</time></div>
  <div className="trail-meta"><span>{recordedActor(e.actor,e.actor_display)}</span>{e.recipient&&<><ArrowRight size={12} aria-label={tr('转交给','to')}/><span>{recordedActor(e.recipient,e.recipient_display)}</span></>}<span>V{e.version_no}</span>
   {expandable?<button type="button" className="text-button trail-member-toggle" aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}>{countLabel}<ChevronDown size={13} aria-hidden="true"/></button>
    :e.scope==='plan'?<span>{grouped&&count?countLabel:tr('整单操作','Plan action')}</span>:!code&&<MaterialLink item={e} onMaterial={onMaterial}/>}
   {grouped&&e.material_count!=null&&e.material_count>0&&e.affected_count!=null&&e.material_count<e.affected_count&&<span>{tr(`留有明细 ${e.material_count} 行`,`Details recorded for ${e.material_count} lines`)}</span>}
   {grouped&&query&&e.matched_count!=null&&e.material_count!=null&&e.matched_count<e.material_count&&<span>{tr(`匹配 ${e.matched_count} 行`,`${e.matched_count} matching`)}</span>}
  </div>
  {onHandoff&&!code&&e.action==='转交复审'&&e.event_id!==handoff&&<button type="button" className="text-button" onClick={()=>onHandoff(e.event_id,e.version_no)}>{tr('查看该次交接','View this handoff')}<ArrowRight size={12}/></button>}
  {e.note&&<p className="trail-note">{e.note}</p>}
  <Changes changes={e.changes||[]}/>
  {expanded&&expandable&&<EventMaterials version={version} eventId={e.event_id} handoff={handoff} query={query} onMaterial={onMaterial}/>}
 </li>
}

export default function MaterialTrail({version,code='',handoff='',onMaterial,onHandoff,onTransfers}:{version:string;code?:string;handoff?:string;onMaterial?:MaterialLinkHandler;onHandoff?:HandoffHandler;onTransfers?:(items:Handoff[])=>void}){
 const [search,setSearch]=useState(''),[query,setQuery]=useState(''),[page,setPage]=useState(1),[retry,setRetry]=useState(0)
 const [data,setData]=useState<Page|null>(null),[error,setError]=useState(''),[loading,setLoading]=useState(true)
 const scroll=useRef<HTMLDivElement>(null)
 useEffect(()=>{
  const timer=window.setTimeout(()=>{setQuery(search.trim());setPage(1)},180)
  return()=>window.clearTimeout(timer)
 },[search])
 useEffect(()=>{
  const controller=new AbortController()
  setError('');setLoading(true)
  const params=new URLSearchParams({page:String(page)})
  if(query)params.set('q',query)
  if(code)params.set('material_code',code)
  if(handoff)params.set('handoff',handoff)
  api<Page>('/versions/'+version+'/material-trail?'+params,undefined,'GET',undefined,controller.signal)
   .then(result=>{
    if(controller.signal.aborted)return
    setData(result);setLoading(false)
    if(!code&&result.transfers)onTransfers?.(result.transfers)
    if(scroll.current)scroll.current.scrollTop=0
   }).catch(err=>{if(!controller.signal.aborted){setError(err.message);setLoading(false)}})
  return()=>controller.abort()
 },[version,code,handoff,query,page,retry,onTransfers])
 const pages=data?Math.max(1,Math.ceil(data.total/data.page_size)):1
 const current=data?.page??page
 const pending=loading||search.trim()!==query
 return <div className="material-trail">
  <div className="record-toolbar"><label className="trail-search"><Search size={15} aria-hidden="true"/><input type="search"
   placeholder={code?tr('搜索操作或操作人','Search action or person'):tr('搜索物料、操作或操作人','Search material, action or person')}
   aria-label={tr('搜索操作记录','Search activity')} value={search} onChange={e=>setSearch(e.target.value)}/></label></div>
  {data?.legacy_partial&&!error&&!loading&&<p className="trail-legacy">{tr('部分旧记录仅保留了整单操作或变更结果。','Some older records contain only the plan action or its outcome.')}</p>}
  {data?.ambiguous_handoff&&!error&&!loading&&<HandoffTimingNote/>}
  <div className="record-scroll" ref={scroll} aria-busy={pending}>
   {error?<><Notice tone="error" message={error}/><button type="button" className="text-button" onClick={()=>setRetry(n=>n+1)}>{tr('重试','Retry')}</button></>:
    pending?<p className="muted">{systemText('正在读取…')}</p>:
    data?.items.length?<ol className="trail-list">{data.items.map(e=><ActivityEntry key={e.event_id+'-'+e.row_id} item={e} version={version} code={code} handoff={handoff} query={query} onMaterial={onMaterial} onHandoff={onHandoff}/>)}</ol>:<p className="muted">{query?tr('没有匹配的记录','No matching activity'):tr('暂无操作记录','No activity recorded')}</p>}
  </div>
  <div className="record-pager"><span aria-live="polite">{!pending&&!error&&tr('共 '+(data?.total??0)+' 次操作',(data?.total??0)+(data?.total===1?' action':' actions'))}</span>
   <button type="button" className="icon-button" disabled={pending||!!error||current<=1} onClick={()=>setPage(current-1)} aria-label={systemText('上一页')}><ChevronLeft size={16}/></button>
   <span>{current} / {pages}</span><button type="button" className="icon-button" disabled={pending||!!error||current>=pages} onClick={()=>setPage(current+1)} aria-label={systemText('下一页')}><ChevronRight size={16}/></button></div>
 </div>
}
