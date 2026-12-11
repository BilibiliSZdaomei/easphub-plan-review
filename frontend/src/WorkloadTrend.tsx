import {useState, type CSSProperties} from 'react'
import {ChartNoAxesColumn, ChevronLeft, ChevronRight, Table2} from 'lucide-react'
import {fmt} from './api'
import {getLanguage, tr} from './i18n'
import {type WorkReport} from './workRecordFields'

export type Interval = 'day' | 'week' | 'month' | 'quarter'
type Series = 'lines' | 'review' | 'released' | 'returned'
const dayMs = 86_400_000
const maxColumns = 32

function ordinal(iso:string, interval:Interval){
  const date = new Date(iso+'T00:00:00Z')
  const day = date.getTime()/dayMs
  if(interval==='day') return day
  if(interval==='week') return Math.floor((day-4)/7)
  const month = date.getUTCFullYear()*12+date.getUTCMonth()
  return interval==='quarter' ? Math.floor(month/3) : month
}

function periodAt(index:number, interval:Interval){
  if(interval==='day'){
    const key = new Date(index*dayMs).toISOString().slice(0,10)
    return {key, tick:key.slice(5).replace('-','/')}
  }
  if(interval==='week'){
    const monday = new Date((4+index*7)*dayMs)
    const thursday = new Date(monday.getTime()+3*dayMs)
    const year = thursday.getUTCFullYear()
    const week = 1+Math.floor((thursday.getTime()-Date.UTC(year,0,1))/(7*dayMs))
    return {key:year+'-W'+String(week).padStart(2,'0'), tick:monday.toISOString().slice(5,10).replace('-','/')}
  }
  const parts = interval==='quarter' ? 4 : 12
  const year = Math.floor(index/parts), n = index%parts+1
  const key = year+'-'+(interval==='quarter'?'Q'+n:String(n).padStart(2,'0'))
  return {key, tick:key}
}

function axisStep(max:number){
  const raw = Math.max(1,max/3)
  const scale = 10**Math.floor(Math.log10(raw))
  return ([1,2,5,10].find(value=>value*scale>=raw)??10)*scale
}

export default function WorkloadTrend({trend,planner,combined=false,interval,onInterval,start,end,clock}:{
  trend:WorkReport['trend'];planner:boolean;combined?:boolean;interval:Interval;onInterval:(next:Interval)=>void;start:string;end:string;clock:string
}){
  const [table,setTable] = useState(false)
  const [measure,setMeasure] = useState<Series>('lines')
  const [back,setBack] = useState(0)
  const [hover,setHover] = useState<string|null>(null)
  const series:Series[]=combined?['lines','review','released','returned']:['lines','released','returned']
  const names:Record<Series,string> = {lines:planner||combined?tr('提交','Submitted'):tr('复审','Reviewed'),review:tr('复审','Reviewed'),released:tr('放行','Released'),returned:planner||combined?tr('退回','Returned'):tr('不批准','Declined')}
  const today = new Date().toISOString().slice(0,10)
  const first=ordinal(start,interval), last=ordinal(clock==='activity'&&end>today?today:end,interval)
  const pages=Math.max(1,Math.ceil((last-first+1)/maxColumns)), latestOffset=Math.min(back,pages-1)
  const to=last-latestOffset*maxColumns, from=Math.max(first,to-maxColumns+1)
  const periods=Array.from({length:Math.max(0,to-from+1)},(_,i)=>{
    const item=periodAt(from+i,interval)
    return {...item, counts:trend[item.key]??{}}
  })
  const peak=Math.max(0,...periods.map(p=>p.counts[measure]??0))
  const step=axisStep(peak), top=step*Math.max(1,Math.ceil(peak/step))
  const ticks=Array.from({length:top/step+1},(_,i)=>top-i*step)
  const hasRecords=Object.keys(trend).length>0
  const active=periods.find(p=>p.key===hover)
  const locale=getLanguage()
  const periodLabel=(key:string)=>interval==='day' ? new Intl.DateTimeFormat(locale,{month:'short',day:'numeric',timeZone:'UTC'}).format(new Date(key+'T00:00:00Z')) : key
  const graphLabel=combined?tr('提交与审核趋势','Submission and review activity'):planner?tr('申报与放行趋势','Submissions and releases'):tr('复审趋势','Review activity')
  return <section className="panel work-block work-trend" aria-label={graphLabel}>
    <header><div className="work-chart-title"><h2>{graphLabel}</h2><span className="work-unit">{tr('物料行','Lines')}</span></div><div className="work-chart-tools">
      <select aria-label={tr('汇总','Group by')} value={interval} onChange={e=>onInterval(e.target.value as Interval)}>
        <option value="day">{tr('按日','Daily')}</option><option value="week">{tr('按周','Weekly')}</option>
        <option value="month">{tr('按月','Monthly')}</option><option value="quarter">{tr('按季','Quarterly')}</option>
      </select>
      <button className="work-icon" aria-pressed={table} aria-label={table?tr('查看图表','Show chart'):tr('查看趋势数据','Show trend data')} title={table?tr('查看图表','Show chart'):tr('查看趋势数据','Show trend data')} onClick={()=>{setTable(!table);setHover(null)}}>{table?<ChartNoAxesColumn size={16}/>:<Table2 size={16}/>}</button>
    </div></header>
    {!hasRecords ? <div className="work-chart-empty"><ChartNoAxesColumn/><span>{tr('本期暂无工作记录','No work recorded in this period')}</span></div> : <>
      {!table&&<div className="work-series" aria-label={tr('趋势指标','Trend metric')}>{series.map(s=><button key={s} data-series={s} aria-pressed={measure===s} onClick={()=>{setMeasure(s);setHover(null)}}><i/>{names[s]}</button>)}</div>}
      {table?<div className="work-trend-table"><table><thead><tr><th>{tr('期间','Period')}</th>{series.map(s=><th key={s}>{names[s]}</th>)}</tr></thead><tbody>{periods.map(p=><tr key={p.key}><td>{p.key}</td>{series.map(s=><td key={s}>{fmt(p.counts[s]??0)}</td>)}</tr>)}</tbody></table></div> :
      <div className="work-chart" data-series={measure}>
        <div className="work-y" aria-hidden="true">{ticks.map(v=><span key={v}>{new Intl.NumberFormat(locale,{notation:'compact',maximumFractionDigits:1}).format(v)}</span>)}</div>
        <div className="work-plot" onPointerLeave={()=>setHover(null)}>
          <div className="work-guides" aria-hidden="true">{ticks.map(v=><i key={v}/>)}</div>
          {periods.map((p,index)=>{
            const n=p.counts[measure]??0
            const showTick=index===0||index===periods.length-1||(index%Math.max(1,Math.ceil(periods.length/5))===0&&index<periods.length-2)
            return <button type="button" key={p.key} className="work-column" aria-label={p.key+' · '+series.map(s=>names[s]+' '+fmt(p.counts[s]??0)).join(' · ')}
              tabIndex={(active?active.key===p.key:index===0)?0:-1} data-active={active?.key===p.key||undefined} onPointerEnter={()=>setHover(p.key)} onFocus={()=>setHover(p.key)} onBlur={()=>setHover(null)}
              onClick={()=>setHover(p.key)} onKeyDown={e=>{if(e.key==='Escape')setHover(null);if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();const next=e.key==='ArrowRight'?e.currentTarget.nextElementSibling:e.currentTarget.previousElementSibling;if(next instanceof HTMLButtonElement)next.focus()}}}>
              <i aria-hidden="true" style={{height:(100*n/top)+'%'}}/>{showTick&&<span className="work-x" aria-hidden="true">{p.tick}</span>}
            </button>
          })}
          {active&&<div className="work-chart-tip" aria-hidden="true" style={{'--tip-x':((periods.indexOf(active)+.5)/periods.length*100)+'%'} as CSSProperties}><b>{periodLabel(active.key)}</b>{series.map(s=><span key={s}>{names[s]} <strong>{fmt(active.counts[s]??0)}</strong></span>)}</div>}
        </div>
      </div>}
      {pages>1&&<div className="work-pager"><button className="work-icon" aria-label={tr('更早的期间','Earlier chart periods')} disabled={latestOffset===pages-1} onClick={()=>{setBack(latestOffset+1);setHover(null)}}><ChevronLeft size={16}/></button><span>{periods[0]?.key} – {periods.at(-1)?.key}</span><button className="work-icon" aria-label={tr('更晚的期间','Later chart periods')} disabled={latestOffset===0} onClick={()=>{setBack(latestOffset-1);setHover(null)}}><ChevronRight size={16}/></button></div>}
    </>}
  </section>
}
