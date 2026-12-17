import {tr} from './i18n'
import {fmt} from './api'

type Val=string|number|null
type Trial={future:Val;volume_delta:Val;gap?:Val}
type Context={trial?:Trial;as_of:string;pack_cm3:Val;volume_source?:'template'|'legacy';fob_usd?:Val;fob_eur?:Val;pack_day:string|null;inverted:boolean;price_source:string;lookup_checks?:string[]|null;source_hash:string;unit:string}
export type RowDetails={
 input:{material_code:string;material_abc?:string;local_abc?:string;sea_plan_qty:Val;air_plan_qty:Val;plan_source?:{sea_column?:string;air_column?:string}}
 result:{lower:Val;upper:Val;future_qty:Val;quantity_gap:Val;sea_feasible?:boolean|null;sea_lower:Val;sea_upper:Val;
          residual_excess:Val;quantity_status:string;review_mode:string;data_status:string;rule_id:string;audit_abc?:string;
          v4_basis?:{fob_usd:Val;unit_cm3:Val};manual_flags?:string[];m:Val}
 quantity_context?:Context
}

export function TrialComparison({row,sea,air,rejected,impact}:{row:RowDetails;sea:string;air:string;rejected:boolean;impact?:Trial}){
 const i=row.input,u=row.quantity_context?.unit
 return <section className="qa-impact qa-trial" aria-live="polite">
   <div className="qa-amounts">
    <span>{tr('海运','Sea')} <b>{i.sea_plan_qty??0} → {sea}</b></span>
    <span>{tr('空运','Air')} <b>{i.air_plan_qty??0} → {air}</b></span>
   </div>
   {impact&&<p>{tr('调整后预计库存','Projected stock')} {impact.future??'—'} {u}{impact.gap!=null&&(' · '+(Number(impact.gap)===0?tr('在区间内','In range'):(Number(impact.gap)>0?tr('仍超','Excess'):tr('仍缺','Shortfall'))+' '+String(impact.gap).replace(/^-/,'')+' '+u))} · {tr('方量变化','Volume change')} {impact.volume_delta==null?tr('缺包装体积','No pack volume'):impact.volume_delta+' m³'}</p>}
   <strong>{rejected?tr('本行不放行，退回后由计划员修改。','No release. The planner can revise after return.'):
    tr('本版放行仍按海运 ','Release still uses sea ')+(i.sea_plan_qty??0)+tr('、空运 ',' and air ')+(i.air_plan_qty??0)+' '+u}</strong>
   {!rejected&&<p>{tr('要采用调整量，请不批准此行，退回修改后再复审。','To use these changes, reject this line and return it for resubmission.')}</p>}
 </section>
}

export function RowEvidence({row}:{row:RowDetails}){
 const {input:i,result:r,quantity_context:c}=row
 if(!c)return null
 const fallback=!['A','B','C','D'].includes(String(i.material_abc||'').toUpperCase())
 const flags:Record<string,string>={price_conflict:tr('价格冲突，取末条','Conflicting prices, last match used'),volume_conflict:tr('体积冲突，取首条','Conflicting volumes, first match used'),price_invalid:tr('原表有无效价格','Invalid source price'),volume_invalid:tr('原表有无效体积','Invalid source volume')}
 const source:Record<string,string>={frozen:tr('留档值','Frozen values'),matched:tr('标准命中','Rule match'),unmatched:tr('标准未匹配','No match'),workbook:tr('计划工作簿','Plan workbook'),unloaded:tr('无可用来源','Unavailable')}
 const excess=r.quantity_status==='ABOVE'
 const data=(n:Val|undefined)=>n==null?tr('缺失','Missing'):Number(n)<0?tr('无效','Invalid'):n
 return <>
  {c.inverted&&<div className="qa-attention" role="alert">{tr('下限高于上限，请核对库存目标与审核标准','Lower limit exceeds upper limit. Check stock targets and rules.')} · {r.lower} / {r.upper}</div>}
  {r.review_mode==='AUTO'&&!c.inverted&&r.sea_feasible!=null&&<div className="qa-amounts qa-range">
    {Number(r.quantity_gap)>0&&<span>{excess?tr('超出上限','Above upper limit'):tr('距下限','Below lower limit')} <strong>{fmt(r.quantity_gap)}</strong></span>}
    {r.sea_feasible?<span>{tr('可行海运量','Feasible sea')} <b>{r.sea_lower} – {r.sea_upper} {c.unit}</b></span>
     :<span>{tr('仅改海运无法达标','Sea adjustment alone cannot meet the target')}{Number(r.residual_excess)>0&&<> · {tr('最多可减','Max reduction')} {i.sea_plan_qty} · {tr('仍超','Remaining excess')} {r.residual_excess} {c.unit}</>}</span>}
  </div>}
  {(i.plan_source?.sea_column||i.plan_source?.air_column)&&<small>{tr('导入时已采用调整量','Applied at import')} · {[i.plan_source?.sea_column&&tr('海运','Sea'),i.plan_source?.air_column&&tr('空运','Air')].filter(Boolean).join(' / ')}</small>}
  {r.v4_basis&&<details className="qa-impact"><summary>{tr('分类与体积依据','Classification and volume')} · {r.audit_abc||'—'} · {source[c.price_source]}</summary>
    <p>{tr('物料分类','Material ABC')} {i.material_abc||'—'} / {tr('本地','Local ABC')} {i.local_abc||'—'} · {fallback?tr('物料分类缺失或无效，取本地值','Material ABC missing or invalid. Using local ABC.'):tr('取物料分类','Using material ABC')} · {r.rule_id}</p>
    {c.volume_source==='template'
      ?<p>{tr('计划单价与体积','Plan unit values')} · {data(c.fob_usd)} USD / {data(c.fob_eur)} EUR · {data(c.pack_cm3)} cm³</p>
      :<>
        <p>{tr('审核标记依据','Rule inputs')} · FOB {data(r.v4_basis.fob_usd)} USD · {data(r.v4_basis.unit_cm3)} cm³</p>
        <p>{tr('包装方量依据','Packing basis')} · {data(c.pack_cm3)} cm³ · {tr('生效','Effective')} {c.pack_day||'—'} · {tr('取值日','As of')} {c.as_of}</p>
      </>}
    {c.lookup_checks?.map(k=><p key={k} className="qa-attention">{flags[k]||k}</p>)}
    {c.lookup_checks==null&&<p>{tr('尚无重复值核对记录','Duplicate checks unavailable')}</p>}
    {c.source_hash&&<small>{tr('审核来源编号','Reference ID')} {c.source_hash}</small>}
  </details>}
 </>
}
