import {tr, systemText} from './i18n'
import {planMessage} from './planMessages'
import {useEffect,useId,useState} from 'react'
import {CheckCircle2,ChevronDown,ChevronLeft,ChevronRight,CircleAlert} from 'lucide-react'
import {api} from './api'
import './draft-issues.css'

type Group=keyof typeof labels
const labels={all:'全部',required:'提交必填',returned:'上轮未通过',above:'偏多',below:'偏少',delay:'建议延迟',air:'空运',manual:'人工判断',advisory:'审核提醒'}
type Row={id:string;material_code:string;material_name:string;groups:Exclude<Group,'all'>[];messages:string[]}
import {Changes,type Delta} from './QuantityImpact'
type Report={edit_impact?:Delta;newly_flagged:number;reminders:number;affected:number;total:number;counts:Record<Exclude<Group,'all'>,number>;page:number;pages:number;rows:Row[];change_rule:boolean}
type Props={
 versionId:string;revision:number;edits:Record<string,Record<string,string>>;busy:boolean
 onRow:(id:string,ids:string[])=>void;onBasis:()=>void
}

export default function DraftIssues({versionId,revision,edits,busy,onRow,onBasis}:Props){
 const [expanded,setExpanded]=useState(false),[group,setGroup]=useState<Group>('all'),[page,setPage]=useState(1)
 const [report,setReport]=useState<Report|null>(null),[loading,setLoading]=useState(true)
 const [error,setError]=useState(''),[retry,setRetry]=useState(0)
 const listId=useId()
 useEffect(()=>{
  const controller=new AbortController()
  setLoading(true);setError('')
  const timer=window.setTimeout(async()=>{
   try{
    const data=await api<Report>(`/versions/${versionId}/issue-preview`,{revision,edits,group,page},undefined,undefined,controller.signal)
    if(!controller.signal.aborted)setReport(data)
   }catch(e){if(!controller.signal.aborted)setError(e instanceof Error?e.message:systemText("核对失败"))}
   finally{if(!controller.signal.aborted)setLoading(false)}
  },Object.keys(edits).length?240:0)
  return ()=>{window.clearTimeout(timer);controller.abort()}
 },[versionId,revision,edits,group,page,retry])
 function showIssues(next:Group,open:boolean){
  setExpanded(open)
  setGroup(open?next:'all')
  setPage(1)
 }
 function toggleGroup(key:Group){
  showIssues(key,!expanded||group!==key)
 }
 const summary=error?systemText("问题清单暂未更新"):loading?systemText("正在核对整份计划…"):report?.affected?tr(`${report.affected} 行需关注`,`${report.affected} rows need attention`):tr(`已核对 ${report?.total??0} 行`,`Checked ${report?.total??0} rows`)
 return <section className="draft-issues" aria-label={systemText("全计划问题")}>
  {loading&&Object.keys(edits).length>0&&<div className="impact-pending" aria-hidden="true">{tr('正在核对修改…','Checking changes…')}</div>}
  {!loading&&!error&&report?.edit_impact&&<div className="qa-impact">
   <b>{tr('未保存','Unsaved')} · {report.edit_impact.after.rows} {tr('行','lines')} · {tr('新增提醒','New alerts')} {report.newly_flagged} {tr('行','lines')}</b>
   <Changes impact={report.edit_impact}/>
  </div>}
  <div className="draft-issues-head">
   <button type="button" aria-expanded={expanded} aria-controls={listId} onClick={()=>showIssues('all',!expanded)}>
    {report&&!report.affected&&!error?<CheckCircle2 size={16}/>:<CircleAlert size={16}/>}
    <strong>{systemText("待处理问题")}</strong><span role="status">{summary}{expanded&&!!report?.affected&&!loading&&!error&&tr(' · '+report.reminders+' 条提醒',' · '+report.reminders+' alerts')}</span><ChevronDown size={14} className={expanded?'turned':''}/>
   </button>
   {!expanded&&!error&&report?.rows[0]&&<button type="button" className="issue-peek" disabled={busy||loading} aria-hidden={loading||undefined}
    title={report.rows[0].messages.map(planMessage).join(' · ')} onClick={()=>onRow(report.rows[0].id,report.rows.map(row=>row.id))}>
    <span>{tr('查看首条','First issue')}</span><ChevronRight size={13}/>
   </button>}
   {report&&<div className="issue-counts">{(['returned','required','advisory'] as const)
    .filter(key=>report.counts[key]>0||(expanded&&group===key))
    .map(key=><button type="button" key={key} aria-expanded={expanded&&group===key} aria-controls={listId}
     onClick={()=>toggleGroup(key)}>{systemText(labels[key])} {report.counts[key]}</button>)}</div>}
   {error&&<button className="text-button" title={error} onClick={()=>setRetry(n=>n+1)}>{systemText("重试")}</button>}
  </div>
  {report?.change_rule&&<button className="text-button issue-basis" disabled={busy} onClick={onBasis}>{systemText("提交前需更换计算依据")}</button>}
  <div id={listId} hidden={!expanded}>{expanded&&<div className="issue-details">
   <div className="issue-groups">{(Object.keys(labels) as Group[]).map(key=><button type="button" key={key} aria-pressed={group===key} onClick={()=>toggleGroup(key)}>{systemText(labels[key])} {key==='all'?report?.affected:report?.counts[key]}</button>)}</div>
   {error?<p role="alert">{error}</p>:report&&<><ul aria-busy={loading}>{report.rows.map(row=><li key={row.id}>
    <button type="button" disabled={busy||loading} onClick={()=>onRow(row.id,report.rows.map(r=>r.id))}>
     <b>{row.material_code}</b><span>{row.material_name}</span><span>{row.messages.map(planMessage).join(' · ')}</span><ChevronRight size={14}/>
    </button></li>)}</ul>
    {!report.rows.length&&<p>{systemText("当前分类没有待处理问题")}</p>}
    {report.pages>1&&<div className="issue-pages"><button aria-label={systemText("上一页问题")} disabled={loading||report.page<=1} onClick={()=>setPage(report.page-1)}><ChevronLeft size={14}/></button><span>{report.page} / {report.pages}</span><button aria-label={systemText("下一页问题")} disabled={loading||report.page>=report.pages} onClick={()=>setPage(report.page+1)}><ChevronRight size={14}/></button></div>}
   </>}
  </div>}</div>
 </section>
}
