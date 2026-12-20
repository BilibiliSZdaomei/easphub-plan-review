import {useState} from 'react'
import {tr} from './i18n'
export type Overlap = {code:string;unit:string;requested:(string|null)[]; submitted:string[];released:string[];
  pending:string[];ordered:string[];transit?:string;net?:string;unverified:boolean}
export function PlanOverlap({rows}:{rows?:Overlap[]}){
  const [limit,more]=useState(25)
  if(!rows?.length)return null
  return <details className="qa-attention">
    <summary>{tr('同仓同期其他计划有相同物料','Same materials in other plans this period')} · {rows.length}</summary>
    <p>{tr('海运 / 空运。复审中、放行和下单均为其他计划的数量。本单在途或未清可能已含登记量。','Sea / air. This plan’s pipeline may include recorded orders. Do not add the two.')}</p>
    <div className="table-scroll"><table><thead><tr>
      {[tr('物料','Material'),tr('本单申报','This plan'),tr('复审中','In review'),tr('已放行','Released'),tr('已登记','Ordered'),tr('待下单','Open'),tr('本单在途或未清','Pipeline')].map(t=><th key={t}>{t}</th>)}
    </tr></thead><tbody>{rows.slice(0,limit).map(r=><tr key={r.code+r.unit}>
      <td>{r.code} · {r.unit}</td><td><strong>{r.requested?.map(q=>q??'—').join(' / ')}</strong></td><td>{r.submitted.join(' / ')}</td><td>{r.released.join(' / ')}</td>
      <td>{r.ordered.join(' / ')}</td><td>{r.unverified?tr('待核对','Check'):r.pending.join(' / ')}</td>
      <td>{r.transit!=null?tr('在途 ','Transit ')+r.transit:r.net!=null?tr('未清 ','Net ')+r.net:'—'}</td>
    </tr>)}</tbody></table></div>
    {rows.length>limit&&<button type="button" className="text-button" onClick={()=>more(limit+50)}>{tr('查看更多','Show more')}</button>}
  </details>
}
