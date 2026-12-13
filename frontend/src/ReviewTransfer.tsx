import {systemText,tr} from './i18n'
import {useEffect, useRef, useState} from 'react'
import ReviewPendingLabel from './ReviewPendingLabel'
import {api} from './api'
import {Modal, Notice} from './ui'
import HandoffBrief, {type Scope} from './plan/HandoffBrief'
import {HandoffProgress} from './ReviewProgress'
import type {ReviewTotals as ReviewProgress} from './plan/workflow'

type Reviewer = {id:string; name:string; username:string}

export default function ReviewTransfer({versionId,progress,handoff,onClose,onTransfer,plan}:{
 plan:Scope
 handoff?:Parameters<typeof HandoffProgress>[0]["data"];
 versionId:string; progress:ReviewProgress; onClose:()=>void; onTransfer:(id:string)=>Promise<void>
}){
 const [reviewers,setReviewers]=useState<Reviewer[]|null>(null)
 const [recipient,setRecipient]=useState('')
 const [error,setError]=useState('')
 const [busy,setBusy]=useState(false)
 const saving=useRef(false)
 useEffect(()=>{
  let active=true
  api<Reviewer[]>('/versions/'+versionId+'/reviewers')
   .then(list=>{if(active)setReviewers(list)})
   .catch(e=>{if(active)setError(e.message)})
  return ()=>{active=false}
 },[versionId])
 return <Modal title={systemText("转交复审")} closeDisabled={busy} onClose={()=>{if(!busy)onClose()}}>
  <form className="modal-body" onSubmit={async e=>{
   e.preventDefault()
   if(!recipient||saving.current)return
   saving.current=true
   setBusy(true);setError('')
   try{await onTransfer(recipient)}catch(e:any){setError(e.message)}finally{saving.current=false;setBusy(false)}
  }}>
   {error&&<Notice tone="error" message={error}/>}
   <label>{systemText("接手人")}<select value={recipient} required disabled={busy||!reviewers?.length}
    onChange={e=>setRecipient(e.target.value)}>
    <option value="">{reviewers===null?systemText("正在读取…"):reviewers.length?systemText("选择复审员"):systemText("暂无其他可接手的复审员")}</option>
    {reviewers?.map(u=><option key={u.id} value={u.id}>{u.name}（{u.username}）</option>)}
   </select></label>
   <HandoffProgress data={handoff} progress={progress}/>
   <HandoffBrief plan={plan} recipient={reviewers?.find(r=>r.id===recipient)?.name} counts={progress} last={handoff?.last_code}/>
   <div className="modal-actions">
    <button className="secondary" type="button" disabled={busy} onClick={onClose}>{systemText("取消")}</button>
    <button className="primary" disabled={!recipient||busy} aria-busy={busy||undefined}><ReviewPendingLabel busy={busy} waiting={tr('正在转交…','Transferring…')}>{systemText("确认转交")}</ReviewPendingLabel></button>
   </div>
  </form>
 </Modal>
}
