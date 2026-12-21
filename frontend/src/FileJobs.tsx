import {useEffect, useState} from 'react'
import { usePlanVisibility } from './plan/usePlanVisibility'
import {api, BASE} from './api'
import {tr} from './i18n'
import FileDownloadLink from './FileDownloadLink'
import {Modal, Notice} from './ui'

type Task = {id:string; kind:string; state:string; created:string; attempts:number; committed:boolean;
  batch_id:string; version_id:string; seq:number; number:string; title:string; issues?:number; warnings?:number;
  filename:string; error?:string; revision?:number}
export default function FileJobs({version,editable,close,resume,openPlan}:{
  version?:string;editable?:boolean;close:()=>void;resume?:(id:string)=>void
  openPlan?:(batch:string,round:string)=>void
}){
  const [tasks,setTasks]=useState<Task[]>()
  const [error,setError]=useState('')
  const [refresh,setRefresh]=useState(0)
  usePlanVisibility(!version && tasks ? tasks.map(t => t.batch_id) : [], missing => {
    setTasks(rows => rows?.filter(task => !missing.has(task.batch_id)))
    setRefresh(n => n + 1)
  })
  useEffect(()=>{
    const request=new AbortController()
    let timer:number|undefined
    async function read(){
      try{
        const list=await api<Task[]>(version ? '/versions/'+version+'/file-jobs' : '/file-jobs',undefined,'GET',undefined,request.signal)
        if(request.signal.aborted)return
        setTasks(list)
        setError('')
        if(list.some(x=>['RUNNING','QUEUED'].includes(x.state)))timer=window.setTimeout(read,2500)
      }catch(e:any){if(!request.signal.aborted)setError(e.message)}
    }
    void read()
    return ()=>{request.abort();clearTimeout(timer)}
  },[version,refresh])
  const states:Record<string,string>={QUEUED:tr('排队中','Queued'),RUNNING:tr('处理中','Processing'),
    FAILED:tr('失败','Failed'),DONE:tr('已完成','Ready')}
  return <Modal title={tr('文件任务','File tasks')} onClose={close} wide>
    <div className="modal-body">
      <div className="actions"><span className="muted">{version ? tr('本版本 · 我的最近 30 项','This version · My last 30 tasks') : tr('所有计划 · 我的最近 30 项','All plans · My last 30 tasks')}</span>
        <button className="text-button" onClick={()=>setRefresh(n=>n+1)}>{tr('刷新','Refresh')}</button></div>
      {error&&<Notice tone="error" message={error}/>}
      {!tasks?.length&&!error&&<p>{tasks?tr('暂无文件任务','No tasks yet'):tr('读取中…','Loading…')}</p>}
      {tasks?.map(t=><div key={t.id} className="qa-impact">
        {openPlan && <p><button className="text-button" onClick={()=>openPlan(t.batch_id,t.version_id)}>
          {t.title} · {t.number} · V{t.seq} →</button></p>}
        <strong style={{overflowWrap:'anywhere'}}>{t.filename}</strong>
        <div className="actions">{new Date(t.created).toLocaleString()} · {t.kind==='import'?tr('导入','Import'):tr('导出','Export')}
        {t.revision?' · R'+t.revision:''} · {t.committed?tr('已导入','Imported'):states[t.state]}
        {t.attempts>1&&' ×'+t.attempts}
        {t.state==='DONE'&&(t.kind==='export'
          ?<FileDownloadLink href={BASE+'/jobs/'+t.id+'/download'} filename={t.filename}>{tr('下载','Download')}</FileDownloadLink>
          :editable&&resume&&!t.committed&&<button className="secondary compact" onClick={()=>resume(t.id)}>{tr('继续核对','Resume check')}</button>)}</div>
        {!!t.issues&&<p role="alert">{tr('需修正','Errors')} · {t.issues}</p>}
        {!!t.warnings&&<p>{tr('待核对','Warnings')} · {t.warnings}</p>}
        {t.error&&<p role="alert">{t.error}</p>}
      </div>)}
    </div>
  </Modal>
}
