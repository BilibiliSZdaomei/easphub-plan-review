import {tr, systemText, warehouseName} from './i18n'
import {useLayoutEffect,useRef,useState} from 'react'
import {ChevronLeft,ChevronRight} from 'lucide-react'
import {labels,planStateLabel} from './api'
import RefreshButton from './RefreshButton'
import {useRefreshQuery} from './useRefreshQuery'
import {Busy,Notice,Modal} from './ui'
import type {ReviewTotals as ReviewProgress} from './plan/workflow'
import VersionChanges from './VersionChanges'
import VersionSwimlane,{type WorkflowEvent} from './VersionSwimlane'
import {recordedActor,type RecordedActorLabel} from './roles'

type Version={id:string;seq:number;state:string}
type EventDetail={released_count?:number;from_reviewer_name?:string;reviewer_name?:string;progress?:ReviewProgress;operation?:string;outcome?:string;reviewed_approved?:number;reviewed_rejected?:number;unreviewed?:number;reason?:string;decision?:string;rows?:number;count?:number;approved?:number;rejected?:number;exception_approved?:number;batch_approved?:number;warning_rows?:number;selected_count?:number;filtered?:boolean;source_number?:string;source_seq?:number;material_codes?:string[]}
type Activity={id:string;action:string;actor:string;actor_display?:RecordedActorLabel;at:string;detail:EventDetail}
type ActivityPage={items:Activity[];total:number;page:number;page_size:number}
const timestamp=()=>new Intl.DateTimeFormat(tr('zh-CN','en-GB'),{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})

function activityTitle(event:Activity){
 if(event.action==='更正计划国家')return tr('更正计划国家','Plan country changed')
 if(event.action==='修改计划名称')return tr('修改计划名称','Plan renamed')
 if(event.action==='放行备料')return tr('放行备料','Released for ordering')
 if(event.detail.operation){
  if(event.action==='撤销明细操作')return systemText("撤销 · ")+systemText(event.detail.operation)
  if(event.action==='重做明细操作')return systemText("重做 · ")+systemText(event.detail.operation)
 }
 return systemText(event.action)
}

function eventSummary(detail:EventDetail & {old_title?:string;new_title?:string;old_market?:string;new_market?:string;old_warehouse?:string;new_warehouse?:string},event:string,version:string){
 if(event==='更正计划国家'){
  const source=[warehouseName(detail.old_market||''),detail.old_warehouse].join(' · ')
  const target=[warehouseName(detail.new_market||''),detail.new_warehouse].join(' · ')
  return source+' → '+target+(detail.old_title!==detail.new_title?' / '+detail.old_title+' → '+detail.new_title:'')
 }
 if(event==='修改计划名称')return [detail.old_title,detail.new_title].join(' → ')
 if(event==='退回修改'&&detail.released_count)return tr(`放行 ${detail.released_count} 行，退回 ${detail.selected_count??0} 行`,`Released ${detail.released_count} lines and returned ${detail.selected_count??0}`)
 if(event==='转交复审'){
  const p=detail.progress
  return [detail.from_reviewer_name,detail.reviewer_name].filter(Boolean).join(' → ')+(p?tr(` · 已审 ${p.reviewed}/${p.total}，待审 ${p.pending}`,` · ${p.reviewed}/${p.total} reviewed, ${p.pending} pending`):'')
 }
 if(event==='撤销明细操作'||event==='重做明细操作')return detail.count?systemText("涉及 ")+detail.count+systemText(" 行"):''
 if(detail.outcome==='REJECTED')return [systemText("整单不批准"),detail.rejected+systemText(" 行均不执行"),detail.unreviewed ? detail.unreviewed+systemText(" 行未审") : ''].filter(Boolean).join(' · ')
 if(detail.outcome==='APPROVED')return [systemText("整单通过"),detail.approved+systemText(" 行"),detail.exception_approved ? systemText("含例外批准 ")+detail.exception_approved+systemText(" 行") : ''].filter(Boolean).join(' · ')
 if(event==='完成终审' && version==='PARTIALLY_APPROVED')return [planStateLabel(version),systemText("原行意见：批准 ")+(detail.approved??0)+systemText(" 行，不批准 ")+(detail.rejected??0)+systemText(" 行")].join(' · ')
 if(detail.source_number)return detail.source_number+tr(` · 第 ${detail.source_seq} 版`, ` · Version ${detail.source_seq}`)
 if(detail.decision&&detail.count!==undefined)return [(labels[detail.decision]||detail.decision)+' '+detail.count+systemText(" 行"),detail.exception_approved?systemText("含例外批准 ")+detail.exception_approved+systemText(" 行"):''].filter(Boolean).join(' · ')
 if(detail.approved!==undefined&&detail.rejected!==undefined)return [systemText("通过 ")+detail.approved+systemText(" 行"),systemText("不批准 ")+detail.rejected+systemText(" 行"),detail.exception_approved?systemText("含例外批准 ")+detail.exception_approved+systemText(" 行"):''].filter(Boolean).join(' · ')
 if(detail.decision&&detail.approved!==undefined)return (labels[detail.decision]||detail.decision)+' '+detail.approved+systemText(" 行")
 if(detail.filtered!==undefined)return (detail.filtered?systemText("筛选结果"):systemText("完整版本"))+' · '+detail.rows+systemText(" 行")
 if(detail.warning_rows!==undefined)return [detail.rows!==undefined?detail.rows+systemText(" 行"):'',detail.warning_rows+systemText(" 行有提醒"),detail.batch_approved?detail.batch_approved+systemText(" 行整批通过"):''].filter(Boolean).join(' · ')
 if(detail.rows!==undefined)return detail.rows+systemText(" 行")
 if(detail.operation)return [systemText(detail.operation),detail.count ? detail.count+systemText(" 行") : ''].filter(Boolean).join(' · ')
 if(detail.count!==undefined)return detail.count+systemText(" 行")
 if(detail.selected_count)return systemText("涉及 ")+detail.selected_count+systemText(" 行")
 return ''
}

type HistoryMode='flow'|'activity'|'compare'

export default function VersionHistory({batchId,versions,selected,current,revision,busy,onSelect,onClose}:{
 batchId:string;versions:Version[];selected:Version;current:string;revision:number;busy:boolean
 onSelect:(id:string)=>void;onClose:()=>void
}){
 const [mode,setMode]=useState<HistoryMode>('flow')
 const [inspected,setInspected]=useState(selected.id),[flowVersion,setFlowVersion]=useState('')
 const [page,setPage]=useState(1),[against,setAgainst]=useState('')
 const scroll=useRef<HTMLDivElement>(null)
 const version=versions.find(v=>v.id===inspected)||selected
 const alternatives=versions.filter(v=>v.id!==version.id)
 const other=alternatives.find(v=>v.id===against)??alternatives.find(v=>v.seq<version.seq)??alternatives[0]
 let path='/batches/'+batchId+'/workflow'
 if(mode==='activity')path='/versions/'+version.id+'/activity?page_size=6&page='+page
 if(mode==='compare'&&other){
   const [older,newer]=other.seq<version.seq?[other,version]:[version,other]
   path='/versions/'+newer.id+'/diff?against='+older.id
 }
 const {data,error,pending,refresh}=useRefreshQuery<any>(path,revision)
 useLayoutEffect(()=>{
   if(scroll.current){scroll.current.scrollTop=0;scroll.current.scrollLeft=0}
 },[path,flowVersion])
 const activity:ActivityPage|undefined=mode==='activity'?data:undefined
 const events:WorkflowEvent[]=mode==='flow'?(data?.items??[]):[]
 const visibleEvents=flowVersion?events.filter(e=>e.version_id===flowVersion):events
 const pages=activity?Math.max(1,Math.ceil(activity.total/activity.page_size)):1
 const openVersion=mode==='flow'?flowVersion:version.id
 const versionTitle=(v:Version)=>tr(`第 ${v.seq} 版`,`Version ${v.seq}`)+' · '+planStateLabel(v.state)+(v.id===current?' · '+systemText('最新版'):'')
 const modes:{key:HistoryMode;label:string}[]=[{key:'flow',label:tr('流转图','Workflow')},{key:'activity',label:tr('操作明细','Activity log')}]
 if(versions.length>1)modes.push({key:'compare',label:tr('版本对比','Compare versions')})
 function browse(id:string){
   if(mode==='flow')setFlowVersion(id)
   if(id){setInspected(id);setPage(1)}
 }
 return <Modal title={systemText('版本记录')} wide onClose={onClose}><div className="record-workspace history-workspace">
  <div className="history-toolbar">
   <div className="history-modes" role="group" aria-label={tr('记录视图','History view')}>
    {modes.map(m=><button type="button" key={m.key} aria-pressed={mode===m.key} onClick={()=>setMode(m.key)}>{m.label}</button>)}
   </div>
   <div className="record-toolbar history-scope">
    <select aria-label={tr('浏览版本','Browse version')} value={mode==='flow'?flowVersion:inspected} onChange={e=>browse(e.target.value)}>
     {mode==='flow'&&<option value="">{tr('全部版本','All versions')}</option>}
     {versions.map(v=><option value={v.id} key={v.id}>{versionTitle(v)}</option>)}
    </select>
    {mode==='compare'&&other&&<select aria-label={tr('对比版本','Compare version')} value={other.id} onChange={e=>setAgainst(e.target.value)}>
     {alternatives.map(v=><option key={v.id} value={v.id}>{tr(`与第 ${v.seq} 版对比`,`Compare with version ${v.seq}`)}</option>)}
    </select>}
    <RefreshButton key={path} className="icon-button" size={15} label={tr('刷新记录','Refresh history')} pending={pending} onRefresh={refresh}/>
   </div>
  </div>
  <div className="record-scroll" aria-busy={pending} ref={scroll}>
   {error&&<Notice message={error} tone="error"/>}
   {!data?(!error&&<Busy/>):mode==='flow'?<VersionSwimlane events={visibleEvents}/>:mode==='compare'?<VersionChanges diff={data}/>:activity?.items.length?activity.items.map(e=>{
    const summary=eventSummary(e.detail,e.action,version.state)
    return <article className="compact-event" key={e.id}><strong>{activityTitle(e)}</strong><small>{recordedActor(e.actor,e.actor_display)}</small><time dateTime={e.at}>{timestamp().format(new Date(e.at))}</time>
     {summary&&<p>{summary}</p>}{(e.detail.reason||!!e.detail.material_codes?.length)&&<details><summary>{tr('备注和涉及物料','Notes and materials')}</summary>
      {e.detail.reason&&<p>{e.detail.reason}</p>}{!!e.detail.material_codes?.length&&<p>{e.detail.material_codes.join('、')}</p>}</details>}</article>
   }):<p className="muted">{systemText('本版暂无操作记录')}</p>}
  </div>
  {(activity||(openVersion&&openVersion!==selected.id))&&<div className="record-pager">
   <span>{activity?tr(`共 ${activity.total} 条`,`${activity.total} events`):''}</span>
   {openVersion&&openVersion!==selected.id&&<button className="text-button" disabled={busy} onClick={()=>onSelect(openVersion)}>{tr('查看此版计划','Open this version')}</button>}
   {activity&&<><button className="icon-button" disabled={page<=1} aria-label={systemText('上一页版本动态')} onClick={()=>setPage(page-1)}><ChevronLeft size={15}/></button><span>{activity.page} / {pages}</span><button className="icon-button" disabled={activity.page>=pages} aria-label={systemText('下一页版本动态')} onClick={()=>setPage(activity.page+1)}><ChevronRight size={15}/></button></>}
  </div>}
 </div></Modal>
}
