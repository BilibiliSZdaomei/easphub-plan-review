import {useState} from 'react'
import {ChevronLeft, ChevronRight, Search} from 'lucide-react'
import {fmt} from './api'
import {getLanguage,tr} from './i18n'
import {label,type CountMap,type FirstRoundCounts,type FirstRoundReport} from './workRecordFields'

export const ratio=(n:number,d:number)=>d?new Intl.NumberFormat(getLanguage(),{style:'percent',maximumFractionDigits:1}).format(n/d):'—'

type Slice={name:string;value:number;ink:string}

function OutcomeRing({slices,positive,total,title}:{slices:Slice[];positive:number;total:number;title:string}){
  let end=0
  const stops=slices.filter(slice=>slice.value>0).map(slice=>{
    const start=end
    end+=slice.value
    return `${slice.ink} ${100*start/total}% ${100*end/total}%`
  })
  return <div className="work-outcome-body">
    <div className="work-ring" style={total&&stops.length?{background:'conic-gradient('+stops.join(',')+')'}:undefined}>
      <div><strong>{ratio(positive,total)}</strong><span>{title}</span></div>
    </div>
    <div className="work-legend">{slices.map(slice=><div key={slice.name}>
      <i aria-hidden="true" style={{background:slice.ink}}/><span>{slice.name}</span><b>{fmt(slice.value)} {tr('行','lines')}</b>
    </div>)}</div>
  </div>
}

export function ReviewDecisions({counts:c}:{counts:CountMap}){
  const slices:Slice[]=[
    {name:label('regular'),value:c.regular,ink:'var(--wr-release)'},
    {name:label('exception'),value:c.exception,ink:'var(--wr-exception)'},
    {name:label('rejected'),value:c.rejected,ink:'var(--wr-return)'}
  ]
  const unspecified=c.approved-c.regular-c.exception, unknown=c.review-c.approved-c.rejected
  if(unspecified>0)slices.push({name:label('APPROVAL_UNSPECIFIED'),value:unspecified,ink:'var(--wr-slate)'})
  if(unknown>0)slices.push({name:label('UNKNOWN'),value:unknown,ink:'var(--ea-border-strong)'})
  return <section className="panel work-block work-outcome"><header><h2>{tr('复审决定','Review decisions')}</h2><span className="work-unit">{c.reviewed_plans!==undefined&&tr(`${fmt(c.reviewed_plans)} 份计划 · `,`${fmt(c.reviewed_plans)} plans · `)}{fmt(c.review)} {tr('行已审','lines reviewed')}</span></header>
    <OutcomeRing slices={slices} positive={c.approved} total={c.review} title={tr('批准率','Approval rate')}/>
    <div className="work-outcome-foot"><span>{tr('批注','Notes')} <b>{fmt(c.notes)}</b> {tr('条','')}</span><span>{tr('涉及','Across')} <b>{fmt(c.annotated)}</b> {tr('行物料','lines')}</span></div>
  </section>
}

function outsideRate(row:FirstRoundCounts){
  return [row.pending>0?tr(`待出结果 ${fmt(row.pending)} 行`,`${fmt(row.pending)} pending`):'',
    row.unknown>0?tr(`结果未记录 ${fmt(row.unknown)} 行`,`${fmt(row.unknown)} unrecorded`):''].filter(Boolean).join(' · ')
}

const pageSize=5
export default function WorkOutcome({report,planner,combined=false}:{report:FirstRoundReport;planner:boolean;combined?:boolean}){
  const [query,setQuery]=useState(''),[page,setPage]=useState(0)
  const {total,plans}=report
  const closed=total.released+total.not_released
  const term=query.trim().toLowerCase()
  const filtered=term?plans.filter(p=>(p.title+' '+p.number).toLowerCase().includes(term)):plans
  const pages=Math.max(1,Math.ceil(filtered.length/pageSize)), current=Math.min(page,pages-1)
  const slices=[
    {name:tr('首轮已放行','Released'),value:total.released,ink:'var(--wr-release)'},
    {name:tr('首轮未放行','Not released'),value:total.not_released,ink:'var(--wr-return)'}
  ]
  const excluded=outsideRate(total)
  return <section className="panel work-block work-first-round" aria-label={tr('首轮放行情况','First-round release')}>
    <header><h2>{tr('首轮放行情况','First-round release')}</h2><span className="work-unit">{combined?tr('按涉及的首轮物料行去重','Distinct first-round lines'):planner?tr('按首次提交的物料行','First submissions'):tr('按参与复审的首轮物料行','First submissions reviewed')}</span></header>
    <div className="first-round-charts">
      <div className="first-round-total"><h3>{tr('总体','Overall')}</h3>
        <OutcomeRing slices={slices} positive={total.released} total={closed} title={tr('首轮放行率','Release rate')}/>
        <p>{tr(`放行中含 ${fmt(total.exceptions)} 行例外批准`,`Includes ${fmt(total.exceptions)} released by exception`)}</p>
        {excluded&&<p>{excluded}</p>}
      </div>
      <div className="first-round-plans">
        <div className="first-round-plan-head"><h3>{tr('按计划','By plan')} <small>{tr(`${fmt(plans.length)} 份`,`${fmt(plans.length)} plans`)}</small></h3>
          {plans.length>pageSize&&<label className="first-round-search"><Search size={14} aria-hidden="true"/><input type="search" aria-label={tr('查找计划','Find a plan')} placeholder={tr('计划名称或编号','Plan name or number')} value={query} onChange={e=>{setQuery(e.target.value);setPage(0)}}/></label>}
        </div>
        {filtered.length?<ul className="first-round-bars">{filtered.slice(current*pageSize,(current+1)*pageSize).map(plan=>{
          const known=plan.released+plan.not_released
          const waiting=outsideRate(plan)
          return <li key={plan.batch}><div className="first-round-identity"><b title={plan.title}>{plan.title}</b><small>{plan.number}</small></div>
            <div className="first-round-result">
              <span className="first-round-count">{known?tr(`${fmt(plan.released)} / ${fmt(known)} 行放行`,`${fmt(plan.released)} / ${fmt(known)} lines released`):tr('暂无首轮放行率','No rate yet')}</span>
              <strong>{ratio(plan.released,known)}</strong>
              <div className="first-round-track" data-known={known>0} aria-hidden="true"><i style={{width:known?(plan.released/known*100)+'%':0}}/></div>
              {waiting&&<small>{waiting}</small>}
            </div>
          </li>
        })}</ul>:<p className="work-empty">{term?tr('没有匹配的计划','No matching plans'):tr('本期暂无首轮记录','No first-round records in this period')}</p>}
        {pages>1&&<div className="work-pager"><button type="button" className="work-icon" aria-label={tr('上一页计划','Previous plans')} disabled={current===0} onClick={()=>setPage(current-1)}><ChevronLeft size={15}/></button><span>{current+1} / {pages}</span><button type="button" className="work-icon" aria-label={tr('下一页计划','Next plans')} disabled={current+1===pages} onClick={()=>setPage(current+1)}><ChevronRight size={15}/></button></div>}
      </div>
    </div><p className="first-round-note">{tr('首轮放行率按已有结果的行数计算。','Release rate uses only lines with a known first-round outcome.')}</p>
  </section>
}
