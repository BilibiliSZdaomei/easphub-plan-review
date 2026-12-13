import {useEffect,useState} from 'react'
import {api,labels} from './api'
import {tr,systemText} from './i18n'

export type ScopeEffect={warehouse:string;state:string;date?:string;rows:number|null;changed:number|null;direction:number|null;examples:{code:string;before:string;after:string}[]}
export function RuleCoverage({rows,ruleId,at}:{rows?:ScopeEffect[];ruleId?:string;at?:string}){
 const [data,setData]=useState(rows),[error,setError]=useState('')
 useEffect(()=>{
  if(rows){setData(rows);return}
  if(!ruleId||!at)return
  const c=new AbortController()
  setData(undefined);setError('')
  api<ScopeEffect[]>('/rules/'+ruleId+'/coverage?at='+encodeURIComponent(at),undefined,'GET',undefined,c.signal)
   .then(v=>{if(!c.signal.aborted)setData(v)}).catch(e=>{if(!c.signal.aborted)setError(e.message)})
  return ()=>c.abort()
 },[rows,ruleId,at])
 return <details className="qa-impact">
  <summary>{tr('各仓最新快照试算','Latest local snapshots')} · {data?tr(data.filter(w=>w.state==='missing').length+' 仓未验证',data.filter(w=>w.state==='missing').length+' unverified'):error||'…'}</summary>
  <div className="table-scroll"><table><thead><tr>{[tr('仓库','Warehouse'),tr('数据日期','Date'),tr('总行数','Rows'),tr('受影响','Affected'),tr('数量结论变化','Changed assessment'),tr('示例','Examples')].map(k=><th key={k}>{k}</th>)}</tr></thead>
  <tbody>{data?.map(w=><tr key={w.warehouse}><td>{w.warehouse}</td>{w.state==='tested'?<>
   <td>{w.date}</td><td>{w.rows}</td><td>{w.changed}</td><td>{w.direction}</td><td>{w.examples.map(e=>e.code+' '+systemText(labels[e.before]||e.before||'—')+' → '+systemText(labels[e.after]||e.after||'—')).join(' / ')}</td>
   </>:<td colSpan={5}>{w.state==='overridden'?tr('更高优先级的标准生效','A more specific rule applies'):tr('缺本仓快照，未验证','No local snapshot. Unverified.')}</td>}</tr>)}</tbody></table></div>
  <small>{tr('仅供核对。需要回退时，复制历史标准并重新试算发布。已提交计划按原版查看。','For comparison. To revert, copy the previous standard and test before publishing. Submitted plans keep their original rules.')}</small>
 </details>
}
