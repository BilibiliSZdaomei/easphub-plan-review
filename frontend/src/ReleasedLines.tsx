import {useState} from 'react'
import FileDownloadLink from './FileDownloadLink'
import {BASE} from './api'
import {getLanguage,tr} from './i18n'

type Round={id:string;seq:number;state:string}
export default function ReleasedLines({batch,version,remaining}:{batch:{id:string;current_id:string;versions:Round[];released_count:number};version:string;remaining:number}) {
  const rounds=batch.versions.filter(v=>v.state==='RELEASED_WITH_RETURNS'||v.id===batch.current_id&&v.state==='APPROVED')
  const [choice,setChoice]=useState<string|null>(null)
  const selected=choice??(rounds.find(v=>v.id===version)||rounds[0])?.id??''
  const query=new URLSearchParams({version_id:selected,lang:getLanguage()})
  return <div className="release-banner"><strong>{tr(`累计放行备料 ${batch.released_count} 行`,`${batch.released_count} lines released to date`)}</strong>
    {remaining>0&&<span>{tr(`本轮待修改 ${remaining} 行`,`${remaining} lines to revise`)}</span>}
    {rounds.length===1&&<span>{tr(`第 ${rounds[0].seq} 版放行`,`Version ${rounds[0].seq} release`)}</span>}
    {rounds.length>1&&<select aria-label={tr('备料清单范围','Release list scope')} value={selected} onChange={e=>setChoice(e.target.value)}>
      {rounds.map(v=><option value={v.id} key={v.id}>{tr(`第 ${v.seq} 版放行`,`Version ${v.seq} release`)}</option>)}<option value="">{tr('历次放行汇总','All releases')}</option></select>}
    <FileDownloadLink className="text-button" filename="Released-lines.xlsx" iconSize={14} href={BASE+'/batches/'+batch.id+'/released.xlsx?'+query}>{tr('导出备料清单','Export released lines')}</FileDownloadLink></div>
}

