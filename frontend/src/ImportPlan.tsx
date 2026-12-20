import {useState,useEffect} from 'react'
import {FileSpreadsheet,ArrowRight} from 'lucide-react'
import {tr, systemText} from './i18n'
import {planMessage} from './planMessages'
import {Modal,Notice,useFormExit} from './ui'
import {api,waitJob,BASE,fmt} from './api'
import {uploadPlan} from './planUpload'
import V3TemplateDownload from './V3TemplateDownload'
import FileDownloadLink from './FileDownloadLink'
import ImportQuantityChoice, {type AdjustedQuantity} from './ImportQuantityChoice'
import {ImportSummary,type Preview} from './QuantityImpact'

export default function ImportPlan({warehouse,legacyPeriod,ver,onClose,onDone,resumeJob}:{resumeJob?:string;warehouse:string;legacyPeriod:boolean;ver:any;onClose:()=>void;onDone:(skipped:number,adopted:number)=>void|Promise<void>}){
 const [file,setFile]=useState<File|null>(null),[job,setJob]=useState<any>(null),[busy,setBusy]=useState(false),[error,setError]=useState('')
 const [selected,setSelected]=useState<Set<number>|null>(null)
 const [airSelected,setAirSelected]=useState<Set<number>|null>(null)
 const adjustments:AdjustedQuantity[]=job?.adjusted_quantities??[]
 const seaChanges=adjustments.filter(c=>c.adjusted!=null)
 const airChanges=adjustments.filter(c=>c.adjusted_air!=null)
 const returning=ver.seq>1
 const needsChoice=!returning&&((seaChanges.length>0&&selected===null)||(airChanges.length>0&&airSelected===null))
 const adoptedByRow=new Map(seaChanges.filter(c=>selected?.has(c.row)).map(c=>[c.row,c.adjusted]))
 const airByRow=new Map(airChanges.filter(c=>airSelected?.has(c.row)).map(c=>[c.row,c.adjusted_air]))
 const full=['v3','v2','legacy'].includes(job?.plan_format)
 const openSource=job?.preview?.some((row:any)=>['V3-1130','V4-1211','V4-1217'].includes(row.source_schema))
 const issues=job?.issues_total??job?.issues?.length??0, validation=job?.validation_total??job?.validation?.length??0
 const firstIssue=job?.issues?.[0]
 const [before,setBefore]=useState<Set<string>|null>(null)
 const [attempt,setAttempt]=useState(0)
 const [preview,setPreview]=useState<{key:string;value?:Preview;error?:string}>({key:''})
 const payload=JSON.stringify({version_id:ver.id,revision:ver.revision,mode:full?'replace':'update_quantities',...(selected!==null?{adjusted_sea_rows:[...selected]}:{}),...(airSelected!==null?{adjusted_air_rows:[...airSelected]}:{})})
 const key=job&&!issues&&!needsChoice?job.id+'|'+attempt+'|'+payload:''
 const ready=!!key&&preview.key===key&&!!preview.value
 const trouble=[...(job?.issues||[]),...(job?.validation||[])]
 const occurrences=new Map<string,number>()
 const identities=new Set<string>(trouble.map(r=>{
   const key=JSON.stringify([r.material_code,r.field,r.message])
   const count=(occurrences.get(key)??0)+1
   occurrences.set(key,count)
   return key+'#'+count
 }))
 useEffect(()=>{
   if(!key)return
   const controller=new AbortController()
   const timer=window.setTimeout(async()=>{
     try{
       const value=await api<Preview>('/imports/'+job.id+'/impact',JSON.parse(payload),'POST',undefined,controller.signal)
       if(!controller.signal.aborted)setPreview({key,value})
     }catch(e:any){if(!controller.signal.aborted)setPreview({key,error:e.message})}
   },adjustments.length ? 240 : 0)
   return ()=>{window.clearTimeout(timer);controller.abort()}
 },[key,job?.id,payload,adjustments.length])
 const [progress,setProgress]=useState('')
 const close=useFormExit(false,busy,onClose)
 useEffect(()=>{
  if(!resumeJob)return
  const request=new AbortController()
  setBusy(true)
  api('/jobs/'+resumeJob,undefined,'GET',undefined,request.signal).then(result=>{
    if(request.signal.aborted)return
    if(result.state!=='DONE'||result.committed_id)throw new Error(tr('任务已变化，请刷新','Refresh the task list'))
    setJob(result)
  }).catch(e=>{if(!request.signal.aborted)setError(e.message)})
    .finally(()=>{if(!request.signal.aborted)setBusy(false)})
  return ()=>request.abort()
 },[resumeJob])
 async function check(){
  if(!file||busy)return
  setBusy(true);setError('')
  try{
   const created=await uploadPlan(file,warehouse,ver.id,setProgress)
   setProgress(systemText('正在检查…'))
   setJob(await waitJob(created.id,state=>setProgress(state.state==='QUEUED'
     ?tr('排队中…','Queued…'):systemText('正在检查…'))))
  } catch(e:any){setError(e.message)}finally{setBusy(false);setProgress('')}
 }
 async function commit(){
  if(!ready||busy)return
  setBusy(true);setError('')
  try{const saved=await api('/imports/'+job.id+'/commit',JSON.parse(payload));await onDone(saved.skipped_released||0,saved.adopted_adjustments||0)}
  catch(e:any){setError(e.message)}finally{setBusy(false)}
 }
 return <Modal title={systemText("导入本次计划")} closeDisabled={busy} onClose={close} wide><div className="modal-body qa-import" data-usage-target="import">
  {error&&<Notice message={error} tone="error"/>}
  {returning && !job && <p>{tr('用最新退回稿填写调整后数量，或只上传物料号和要改的调整列。','Edit the latest returned workbook or upload just material numbers and revised quantities.')}</p>}
  <div className="upload-area"><FileSpreadsheet size={27}/><label><strong>{file?.name||job?.filename||tr('选择审核原表或计划文件','Choose a review workbook or plan file')}</strong><span>{systemText(".xlsx 或 UTF-8 .csv · 最多 10,000 行")}</span><input disabled={busy} type="file" accept=".xlsx,.csv" onChange={e=>{if(job)setBefore(identities);setFile(e.target.files?.[0]||null);setJob(null);setSelected(null);setAirSelected(null);setError('')}}/></label></div>
  {ver.rule?.model==='V4'&&!job&&<small>{tr('单件价格填在「价格」表 M 列，单件体积填在「体积」表 AM 列。仅更新数量时沿用原值。','Edit unit prices in 价格 column M and volumes in 体积 column AM. Quantity-only updates keep the saved values.')}</small>}
  <div className="plan-templates"><V3TemplateDownload versionId={ver.id} chooseMonth={legacyPeriod}/></div>
  {job&&<div className="preview-box"><h3>{full?systemText("完整计划 · 含基础数据"):systemText("计划数量")} · {job.rows} {systemText("行")}</h3>
   {firstIssue?<Notice message={tr(`第 ${firstIssue.row} 行 ${firstIssue.material_code||''} · ${firstIssue.message}${issues>1?`（共 ${issues} 项）`:''}`,`Row ${firstIssue.row} ${firstIssue.material_code||""} · ${planMessage(firstIssue.message)}${issues>1?" ("+issues+" issues)":""}`)} tone="error"/>:<Notice message={full?systemText("按此表替换当前草稿的全部明细和基础数据。"):systemText("已有物料留空保留原量，填 0 清零。新增物料留空按 0。")} tone="info"/>}
   {(issues>0||validation>0)&&<p>{validation>0&&<span>{systemText("字段问题")} {validation} {systemText("项")} </span>}<FileDownloadLink href={BASE+'/imports/'+job.id+'/errors'} filename="import-errors.csv">{systemText("下载错误明细")}</FileDownloadLink></p>}
   {before&&<p>{tr('与上次前 100 条同类问题相比','Compared with previous first 100 per category')} · {tr('已消除','Resolved')} {[...before].filter(id=>!identities.has(id)).length} · {tr('新增','New')} {[...identities].filter(id=>!before.has(id)).length}</p>}
   {!!trouble.length&&<details className="qa-attention"><summary>{tr('问题位置与修复建议','Issues and fixes')} · {issues} {tr('项阻断','blocking')} / {validation} {tr('项需核对','to check')}</summary>{trouble.slice(0,40).map((r:any,n)=><p key={n}><b>{r.sheet} {r.cell||r.row} · {r.material_code}</b> {r.raw_value&&<span>「{r.raw_value}」</span>} {planMessage(r.message)} {r.repair_hint&&planMessage(r.repair_hint)}</p>)}</details>}
   {returning&&<p>{tr('调整量自动生效。留空保留上次有效量，填 0 取消，填原计划量恢复。旧表的「调整后计划」按海运读取。','Revisions apply automatically. Blank keeps the last amount, 0 cancels, and the original quantity restores it. Legacy Revised plan applies to sea.')}</p>}
   {!returning&&job.preview?.some((r:any)=>['V4-1211','V4-1217'].includes(r.source_schema))&&<p>{tr('海运和空运分别选择。未采用的调整量仅供参考，旧表的「调整后计划」按海运读取。','Choose revisions separately for sea and air. The legacy Revised plan applies to sea only.')}</p>}
   {!returning&&seaChanges.length>0&&<ImportQuantityChoice mode="sea" changes={seaChanges} selected={selected} onChange={setSelected} disabled={busy}/>}
   {!returning&&airChanges.length>0&&<ImportQuantityChoice mode="air" changes={airChanges} selected={airSelected} onChange={setAirSelected} disabled={busy}/>}
   {job.adjustments_released>0&&<p>{tr(`${job.adjustments_released} 行调整涉及已放行物料，导入时会跳过。`,`${job.adjustments_released} revised rows have already been released and will be skipped.`)}</p>}
   {key&&(ready?<ImportSummary data={preview.value!}/>:preview.key===key&&preview.error?<div><Notice message={preview.error} tone="error"/><button type="button" className="text-button" onClick={()=>setAttempt(i=>i+1)}>{tr('重试预览','Retry preview')}</button></div>:<p role="status">{tr('正在核对整份草稿…','Checking the complete draft…')}</p>)}
   <small>{tr('文件节选 · 最多 8 行','File sample · up to 8 rows')}</small>
   {returning ? ready && <table><thead><tr><th>{systemText('物料号')}</th><th>{tr('生效海运量','Effective sea')}</th><th>{tr('生效空运量','Effective air')}</th></tr></thead>
    <tbody>{preview.value?.effective_preview?.map(i=><tr key={i.code}><td>{i.code}</td><td>{fmt(i.sea)}</td><td>{fmt(i.air)}</td></tr>)}</tbody></table>
    : <table><thead><tr><th>{systemText("物料号")}</th>{full&&<th>{systemText("在库")}</th>}{openSource&&<th>{systemText('未清数量')}</th>}<th>{systemText("海运")}</th><th>{systemText("空运")}</th></tr></thead><tbody>{job.preview?.map((i:any,n:number)=><tr key={n}><td>{i.material_code}</td>{full&&<td>{i.on_hand_qty??'—'}</td>}{openSource&&<td>{fmt(i.open_order_net_qty)}</td>}<td>{adoptedByRow.get(i.source.row)??((i.source_values??i).sea_plan_qty||'—')}</td><td>{airByRow.get(i.source.row)??((i.source_values??i).air_plan_qty||'—')}</td></tr>)}</tbody></table>}
  </div>}
  <div className="modal-actions"><button className="secondary" disabled={busy} onClick={close}>{systemText("取消")}</button>
   {job?<button className="primary" disabled={busy||!ready} data-usage-target="import" onClick={commit}>{busy?systemText("正在导入…"):systemText("确认导入")}</button>:<button className="primary" disabled={!file||busy} data-usage-target="import" onClick={check}>{busy?progress||systemText("正在检查…"):systemText("检查文件")}<ArrowRight size={15}/></button>}
  </div>
 </div></Modal>
}
