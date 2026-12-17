import {useState} from 'react'
import {fmt} from './api'
import {tr} from './i18n'
import {planMessage} from './planMessages'

type Amount=string|null
type Sums=Record<string,Amount>
export type Freight={sea:Sums;air:Sums}
export type Totals=Freight & {rows:number;invalid:number;matched?:number;partial?:boolean;volume?:Amount}
export type Delta={before:Totals;after:Totals;delta:Freight}
export type Checks={adopted:number;unexplained:number;conflict_count:number;conflicts:string[];trial_count:number;trials:{code:string;sea:Amount;air:Amount;trial:Amount;trial_air:Amount;unit:string}[]}
export type Preview=Delta & {effective_preview?:{code:string;sea:Amount;air:Amount}[];mode:string;updated:number;removed:string[];added:string[];carried:number;skipped:number;adopted:number;revision:number;required_count:number;required:{code:string;messages:string[]}[];months:string[];expected_months:string[];blank:Record<string,number>;zeros:Record<string,number>;absent:string[];checks:Checks}

const numberText=(v:Amount,sign:boolean)=>v==null?tr('待核','Check'):(sign&&Number(v)>0?'+':'')+v
const printSums=(s:Sums,sign=false)=>Object.entries(s).map(([u,n])=>numberText(n,sign)+' '+u).join(' / ')||'—'

export function FreightLine({data,title,delta=false}:{data:Totals|Freight;title:string;delta?:boolean}){
 const totals='rows' in data?data:null
 return <div className="qa-amounts">
  <b>{title}</b>
  <span>{tr('海运','Sea')} <strong>{printSums(data.sea,delta)}</strong></span>
  <span>{tr('空运','Air')} <strong>{printSums(data.air,delta)}</strong></span>
  {totals?.matched!==undefined&&<span>{totals.partial?tr('已核算','Known'):tr('方量','Volume')} <strong>{fmt(totals.volume)} m³</strong> · {tr('匹配','Matched')} {totals.matched}/{totals.rows}</span>}
  {!!totals?.invalid&&<em>{tr('数量待核','Check quantities')} {totals.invalid}</em>}
 </div>
}

export function QuantityChecks({data}:{data?:Checks}){
 const [limit,setLimit]=useState(12)
 if(!data)return null
 return <>
  {data.adopted>0&&<p>{tr('导入时采用调整量','Revised at import')} · {data.adopted} {tr('行','lines')}</p>}
  {data.unexplained>0&&<p>{tr('例外批准未填原因','Exceptions without a reason')} · {data.unexplained}</p>}
  {data.conflict_count>0&&<details className="qa-attention"><summary>{tr('库存下限高于上限，需核对标准','Lower limit above upper limit. Check standard')} · {data.conflict_count}</summary><p>{data.conflicts.join(' / ')}</p></details>}
  {data.trial_count>0&&<details className="qa-attention"><summary>{tr('复审建议与提交量不同，放行按提交量','Suggestions differ. Release uses submitted quantities')} · {data.trial_count}</summary>
    {data.trials.slice(0,limit).map(x=><p key={x.code}>{x.code}　{tr('海运','Sea')} {x.sea??0} → {x.trial??x.sea??0}　{tr('空运','Air')} {x.air??0} → {x.trial_air??x.air??0} {x.unit}</p>)}
    {limit<data.trials.length&&<button type="button" className="text-button" onClick={()=>setLimit(n=>n+50)}>{tr('查看更多','Show more')}</button>}
  </details>}
 </>
}

export function Changes({impact}:{impact:Delta}){
 return <><FreightLine data={impact.after} title={tr('修改后','After')}/><FreightLine data={impact.delta} title={tr('净变化','Change')} delta/></>
}

export function ImportSummary({data}:{data:Preview}){
 const aligned=data.expected_months.length===6&&data.months.length===6&&data.months.every((value,n)=>{
   const m=value.match(/(\d{4})[-/.年](\d{1,2})/)
   return m&&m[1]+'-'+m[2].padStart(2,'0')===data.expected_months[n]
 })
 const update=data.mode==='update_quantities'
 const [query,setQuery]=useState('')
 const matches=data.removed.filter(code=>code.toLowerCase().includes(query.trim().toLowerCase()))
 return <div className="qa-impact" aria-live="polite">
  <h4>{update?tr('仅更新数量','Update quantities'):tr('整表替换草稿','Replace draft')} · {data.before.rows} → {data.after.rows} {tr('行','lines')}</h4>
  <p>{tr('新增','New')} {data.added.length}　{tr('覆盖','Updated')} {data.updated}　{tr('保留','Kept')} {data.carried}　{tr('移除','Removed')} {data.removed.length}　{tr('跳过已放行','Released, skipped')} {data.skipped}</p>
  {data.removed.length>0&&<details className="qa-attention"><summary>{tr('查看将移除的物料','Check removed materials')}</summary><input aria-label={tr('查找移除物料','Search removed materials')} value={query} onChange={e=>setQuery(e.target.value)} placeholder={tr('搜索物料号','Material number')}/><p>{matches.slice(0,60).join(' / ')||'—'}{matches.length>60?' …':''}</p></details>}
  <Changes impact={data}/>
  {(['sea','air'] as const).map(mode=>{
    const key=mode+'_plan_qty'
    return <small key={key}>{mode==='sea'?tr('海运','Sea'):tr('空运','Air')} · {data.absent.includes(key)?tr('未提供此列','Column missing'):tr('空白','Blank')+' '+(data.blank[key]||0)+' / '+tr('填 0','Zero')+' '+(data.zeros[key]||0)}</small>
  })}
  {update&&<p>{tr('已有行留空或缺列保留原量，填 0 才清零。','Existing lines retain blanks or missing columns. Enter 0 to clear.')}</p>}
  {data.months.length>0&&<p>{tr('文件销量月份','File months')} · {data.months.join(' / ')}<br/>{tr('本期应填','Expected')} · {data.expected_months.join(' / ')||'—'}</p>}
  {data.months.length>0&&!aligned&&<p className="qa-attention">{tr('文件月份与本期不一致或无法识别，请先核对。','File months differ or cannot be identified. Check before importing.')}</p>}
  {!!data.required_count&&<details className="qa-attention"><summary>{tr('提交前需补齐','Required before submission')} · {data.required_count} {tr('行','lines')}</summary>
   {data.required.map(r=><p key={r.code}>{r.code} · {r.messages.map(planMessage).join(' / ')}</p>)}
   {data.required_count>data.required.length&&<small>{tr('此处显示前 40 行，可在草稿自审中查看全部。','First 40 shown. Check all in draft review.')}</small>}
  </details>}
  <QuantityChecks data={data.checks}/>
 </div>
}
