import type {CSSProperties} from 'react'
import {
  ArrowDown,ArrowLeft,ArrowRight,ArrowRightLeft,Ban,CheckCircle2,ClipboardList,
  Copy,FileCheck2,GitBranch,LogIn,PackageCheck,RotateCcw,Send,SlidersHorizontal,Upload,UserRound,
} from 'lucide-react'
import {formatReviewTime} from './api'
import {recordedActor,type RecordedActorLabel} from './roles'
import {systemText,tr} from './i18n'
import './version-swimlane.css'

type WorkflowDetail={
  reason?:string;outcome?:string;source_number?:string;source_seq?:number;next_seq?:number;
  rows?:number;count?:number;released_count?:number;selected_count?:number;
  approved?:number;rejected?:number;exception_approved?:number;unreviewed?:number;
  notification_recipient?:'ALL'|'USER';progress?:{reviewed:number;pending:number;total:number};
}
export type WorkflowEvent={
  id:string;action:string;at:string;version_id:string;seq:number;actor_id:string;actor:string;
  actor_role?:string|null;actor_display?:RecordedActorLabel;
  target_id?:string;target?:string;target_role?:string;target_display?:RecordedActorLabel;detail:WorkflowDetail;
}

function personKey(id?:string,name?:string){
  return id|| (name?'legacy-name:'+name:'unknown-person')
}
function eventStyle(event:WorkflowEvent){
  switch(event.action){
    case '新建计划':return {Icon:ClipboardList,label:tr('创建计划','Plan created'),tone:'neutral'}
    case '复制为新计划':return {Icon:Copy,label:tr('复制为新计划','Plan copied'),tone:'neutral'}
    case '确认计划导入':return {Icon:Upload,label:tr('导入计划','Plan imported'),tone:'neutral'}
    case '切换计算依据':return {Icon:SlidersHorizontal,label:tr('更换计算依据','Calculation basis changed'),tone:'neutral'}
    case '提交复审':return {Icon:Send,label:event.seq>1?tr('重新提交复审','Resubmitted for review'):tr('提交复审','Submitted for review'),tone:'route'}
    case '领取复审':return {Icon:LogIn,label:tr('领取复审','Review claimed'),tone:'route'}
    case '转交复审':return {Icon:ArrowRightLeft,label:tr('转交复审','Review transferred'),tone:'route'}
    case '退回修改':return {Icon:RotateCcw,label:tr('退回修改','Returned for changes'),tone:'return'}
    case '放行备料':return {Icon:PackageCheck,label:tr('放行备料','Released for ordering'),tone:'approved'}
    case '完成终审':
      if(event.detail.outcome==='APPROVED')return {Icon:CheckCircle2,label:tr('整单通过','Plan approved'),tone:'approved'}
      if(event.detail.outcome==='REJECTED')return {Icon:Ban,label:tr('整单不批准','Plan rejected'),tone:'rejected'}
      if(event.detail.outcome==='PARTIALLY_APPROVED')return {Icon:FileCheck2,label:tr('部分通过','Partially approved'),tone:'neutral'}
      return {Icon:FileCheck2,label:tr('完成终审','Final review completed'),tone:'neutral'}
    case '作废计划':return {Icon:Ban,label:tr('作废计划','Plan voided'),tone:'rejected'}
    default:return {Icon:GitBranch,label:systemText(event.action),tone:'neutral'}
  }
}
function eventCounts(event:WorkflowEvent){
  const d=event.detail
  switch(event.action){
    case '复制为新计划':return d.source_number?d.source_number+(d.source_seq?' · V'+d.source_seq:''):''
    case '确认计划导入':return d.rows!=null?tr(`导入 ${d.rows} 行`,`${d.rows} lines imported`):''
    case '提交复审':return d.notification_recipient==='ALL'?tr('推送对象：全部复审员','Audience: all reviewers'):''
    case '转交复审':return d.progress?tr(`已审 ${d.progress.reviewed} · 待审 ${d.progress.pending}`,`${d.progress.reviewed} reviewed · ${d.progress.pending} pending`):''
    case '放行备料':return d.count!=null?tr(`已放行 ${d.count} 行`,`${d.count} lines released`):''
    case '退回修改':return [
      d.released_count===0?tr('整单退回','Entire plan returned'):'',
      d.selected_count?tr(`${d.selected_count} 行需修改`,`${d.selected_count} lines to revise`):'',
      d.next_seq!=null?tr(`生成第 ${d.next_seq} 版`,`Version ${d.next_seq} created`):'',
    ].filter(Boolean).join(' · ')
    case '完成终审':return [
      d.approved!=null?tr(`批准 ${d.approved}`,`${d.approved} approved`):'',
      d.rejected!=null?tr(`不批准 ${d.rejected}`,`${d.rejected} rejected`):'',
    ].filter(Boolean).join(' · ')
    default:return ''
  }
}
function destinationLabel(action:string){
  if(action==='提交复审')return tr('指定复审','Review requested')
  if(action==='退回修改')return tr('待修改','For revision')
  return tr('转交给','Assigned to')
}

export default function VersionSwimlane({events}:{events:WorkflowEvent[]}){
  if(!events.length)return <div className="workflow-empty"><GitBranch size={22} aria-hidden="true"/>{tr('暂无流转记录','No workflow events recorded')}</div>
  const people=new Map<string,{name:string;label:string;roles:Set<string>}>()
  function addPerson(id:string|undefined,name:string|undefined,role:string|null|undefined,display:RecordedActorLabel|undefined){
    const key=personKey(id,name)
    const person=people.get(key)??{name:'',label:'',roles:new Set<string>()}
    if(name)person.name=name
    if(role)person.roles.add(role)
    if(!person.label||role)person.label=recordedActor(name,display)
    people.set(key,person)
  }
  for(const event of events){
    addPerson(event.actor_id,event.actor,event.actor_role,event.actor_display)
    if(event.target_id||event.target)addPerson(event.target_id,event.target,event.target_role,event.target_display)
  }
  const lanes=Array.from(people.keys())
  const unknown=tr('姓名未记录','Name not recorded')
  const locale=tr('zh-CN','en-GB')
  const date=new Intl.DateTimeFormat(locale,{year:'numeric',month:'2-digit',day:'2-digit'})
  const time=new Intl.DateTimeFormat(locale,{hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
  return <div className="version-swimlane">
    <table className="workflow-table" aria-label={tr('按经办人查看计划流转','Plan workflow by participant')}
      style={{'--workflow-lanes':lanes.length} as CSSProperties}>
      <colgroup><col className="workflow-time-track"/>{lanes.map(key=><col key={key}/>)}</colgroup>
      <thead><tr><th scope="col" className="workflow-time-heading">{tr('时间','Time')} <ArrowDown size={12} aria-hidden="true"/></th>
        {Array.from(people,([key,person])=><th key={key} scope="col" className="workflow-lane-title" data-lane-id={key}>
          <span><UserRound size={13} aria-hidden="true"/>{person.roles.size>1?(person.name||unknown):person.label}</span>
        </th>)}
      </tr></thead>
      <tbody>{events.map((event,index)=>{
        const source=personKey(event.actor_id,event.actor)
        const target=(event.target_id||event.target)?personKey(event.target_id,event.target):null
        const from=lanes.indexOf(source),to=target?lanes.indexOf(target):from
        const across=to!==from
        const actorLabel=recordedActor(event.actor,event.actor_display)
        const targetName=target?recordedActor(event.target,event.target_display):''
        const targetLabel=destinationLabel(event.action)
        const {Icon,label,tone}=eventStyle(event)
        const shown=eventCounts(event)
        const at=new Date(event.at)
        const note=event.detail.reason
        return <tr key={event.id} className="workflow-step" data-action={event.action} data-event-id={event.id} data-version-id={event.version_id}
          data-tone={tone} data-version-start={index>0&&event.seq!==events[index-1].seq||undefined}>
          <th scope="row" className="workflow-time">
            {Number.isFinite(at.getTime())?<time dateTime={event.at} title={formatReviewTime(event.at)}><span>{date.format(at)}</span><strong>{time.format(at)}</strong></time>:<span>{tr('时间未记录','Time unknown')}</span>}
            <small>V{event.seq}</small>
          </th>
          {lanes.map((lane,i)=>{
            const isSource=source===lane,isTarget=across&&target===lane
            const bridge=across&&i>=Math.min(from,to)&&i<=Math.max(from,to)
            return <td key={lane} className="workflow-cell" data-lane-id={lane} data-source={isSource||undefined} data-target={isTarget||undefined}
              data-bridge={bridge?(i===Math.min(from,to)?'start':i===Math.max(from,to)?'end':'through'):undefined}>
              {isSource&&<div className="workflow-node" title={actorLabel}>
                <span className={people.get(lane)!.roles.size>1?'workflow-step-actor':'workflow-mobile-actor'}>{actorLabel}</span>
                <strong><Icon size={15} aria-hidden="true"/>{label}</strong>
                {shown&&<p>{shown}</p>}
                {target&&<p className={across?'workflow-mobile-destination':'workflow-self-destination'}>
                  <ArrowRight size={12} aria-hidden="true"/>{targetLabel} · {targetName}
                </p>}
                {note&&<details><summary>{tr('备注','Note')}</summary><p>{note}</p></details>}
              </div>}
              {isTarget&&<span className="workflow-destination">
                {from<to?<ArrowRight size={13} aria-hidden="true"/>:<ArrowLeft size={13} aria-hidden="true"/>}
                <span>{targetLabel} · {targetName}</span>
              </span>}
            </td>
          })}
        </tr>
      })}</tbody>
    </table>
  </div>
}
