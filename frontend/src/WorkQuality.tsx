import type {WorkReport} from './workRecordFields'
import {label} from './workRecordFields'
import {ratio} from './WorkOutcome'
import {StageTime} from './Workflow'
import {tr} from './i18n'

export function WorkQuality({data,reviewer,open}:{data:WorkReport;reviewer:boolean;open:(metric:string,group?:string,q?:string)=>void}){
 const first=data.first_round.total
 const source=data.quality.reduce((a,b)=>a+b.references,0)
 const gaps=data.quality.reduce((a,b)=>a+b.gaps,0)
 const missing=data.quality.reduce((a,b)=>a+b.unexplained,0)
 return <section className="panel work-block qa-work">
  <header><h2>{tr('例外与返工','Exceptions and rework')}</h2></header>
  <div className="qa-picker">
   <button className="secondary" onClick={()=>open('first_exception')}>{tr('首轮放行中例外','Exceptions in first releases')} {first.exceptions} / {first.released} · {ratio(first.exceptions,first.released)}</button>
   <button className="secondary" onClick={()=>open('without_reason')}>{label('without_reason')} {missing}</button>
   <button className="secondary" onClick={()=>open('unknown_first')}>{label('unknown_first')} {first.unknown}</button>
   <button className="secondary" onClick={()=>open('source_gap')}>{tr('V4 价格与体积齐全','V4 price and volume coverage')} {ratio(source-gaps,source)} · {label('source_gap')} {gaps}</button>
  </div>
  <details><summary>{tr('按仓库、标准和本版总行数核对','Check by warehouse, rule and round size')}</summary>
   <div className="work-table-scroll"><table><thead><tr>{[tr('仓库','Warehouse'),tr('标准','Rule'),tr('计划规模','Size'),label('quality'),label('missing'),label('source_gap'),label('without_reason')].map(k=><th key={k}>{k}</th>)}</tr></thead>
    <tbody>{data.quality.map(g=><tr key={g.key}><td>{g.warehouse}</td><td>{g.standard}</td><td>{g.band}</td>
     {([['quality',g.rows],['missing',g.missing],['source_gap',g.references?g.gaps:'—'],['without_reason',g.unexplained]] as const).map(([k,v])=><td key={k}><button disabled={v==='—'} onClick={()=>open(k,g.key)}>{v}</button></td>)}
    </tr>)}</tbody></table></div>
  </details>
  {!!data.reasons.length&&<details><summary>{tr('常见退回意见','Return feedback')}</summary>
   {data.reasons.map(([text,n])=><button className="work-drill" key={text} onClick={()=>open(reviewer?'rejected':'returned','',text)}>{text||tr('未填','No note')} · {n}</button>)}
  </details>}
  {!!data.wait.length&&<details><summary>{tr('当前积压，按自然时长','Backlog by elapsed time')} · {data.wait.length}</summary>
   {data.wait.map(w=><button key={w.version} className="work-drill" onClick={()=>open(w.phase==='RETURNED'?'fix':'pending','',w.number)}>
    {w.warehouse} · {w.number} · {w.count} <StageTime state={w.phase} seconds={w.seconds} queue={null}/></button>)}
  </details>}
 </section>
}
