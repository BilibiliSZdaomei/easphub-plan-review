import { MotionGroup } from './MotionGroup'
import {useEffect, useState} from 'react'
import {BarChart3, ChevronLeft, ChevronRight, Plane, Ship} from 'lucide-react'
import {api} from './api'
import {getLanguage, tr, systemMessage} from './i18n'
import './plan-overview.css'

type Scope = 'pending'|'released'
type Abc = 'material_abc'|'local_abc'
type Missing = {version_id:string; code:string; name:string; as_of:string}
type Summary = {
  rows:number; matched:number; missing_count:number; missing_page_size:number; missing:Missing[]; can_fill:boolean; invalid_qty_rows:number
  sea_qty:string|null; air_qty:string|null; sea_m3:string|null; air_m3:string|null; total_m3:string|null; partial_volume:boolean
  freight_units?:Record<'sea'|'air',Record<string,string|null>>
  abc:Record<Abc,Record<string,number>>; special:Record<string,number>
  abc_m3:Record<Abc,Record<string,string|null>>; special_m3:Record<string,string|null>
  source_from:string|null; source_to:string|null
  volume_source:'template'|'legacy'; price_matched:number; missing_prices:Missing[]
  total_usd:string|null; sea_usd:string|null; air_usd:string|null; partial_price:boolean
  total_eur:string|null; sea_eur:string|null; air_eur:string|null
}
type OverviewResults = {plan:Summary; progress:Record<Scope,Summary>}
type VersionScope = {version:string; revision:number; state:string}
type Props = VersionScope & {round:number; onLocate:(row:Missing)=>void}

function format(value:string|number|null, digits=2) {
  if(value===null)return '—'
  const n=Number(value)
  if(n>0 && n<10**-digits) return '<'+(10**-digits).toFixed(digits)
  return new Intl.NumberFormat(getLanguage(),{maximumFractionDigits:digits}).format(n)
}

function money(value:string|null) {
  if(value==null)return '—'
  if(Number(value)>0&&Number(value)<0.01)return '<0.01'
  return new Intl.NumberFormat(getLanguage(),{minimumFractionDigits:2,maximumFractionDigits:2}).format(Number(value))
}

function Value({data}:{data:Summary}) {
  const title=[tr('海运','Sea')+' '+money(data.sea_usd)+' USD / '+money(data.sea_eur)+' EUR',
    tr('空运','Air')+' '+money(data.air_usd)+' USD / '+money(data.air_eur)+' EUR'].join('\n')
  return <span className="overview-value" title={title} aria-label={title}>
    {data.partial_price?tr('已核算货值','Known value'):tr('货值','Value')}
    <span><b>{money(data.total_usd)}</b> USD</span>
    <span><b>{money(data.total_eur)}</b> EUR</span>
  </span>
}

function freightQuantity(data:Summary, mode:'sea'|'air') {
  if(!data.freight_units) return format(mode==='sea'?data.sea_qty:data.air_qty)+' pcs'
  const amounts=Object.entries(data.freight_units[mode])
  if(!amounts.length) return '0 pcs'
  const active=amounts.filter(([,value])=>value===null||Number(value)!==0)
  return (active.length?active:amounts).sort(([a],[b])=>Number(b==='pcs')-Number(a==='pcs')||a.localeCompare(b))
    .map(([unit,value])=>format(value)+' '+unit).join(' + ')
}

function distribution(counts:Record<string,number|string|null>) {
  return Object.entries(counts).sort(([a],[b])=>Number(!a)-Number(!b)||a.localeCompare(b,undefined,{numeric:true}))
}

function classLabel(key:string) {
  if(!key)return tr('未分类','Unclassified')
  return key==='MAINTENANCE'?'Maintenance':key
}

function AbcBar({counts,total}:{counts:Record<string,number|string|null>;total:number}) {
  return <span className="overview-abc-bar" aria-hidden="true">{distribution(counts).map(([key,count])=>
    <i key={key} data-class={key} style={{width:(total?100*Number(count)/total:0)+'%'}}/>)}</span>
}

function useOverview<S extends keyof OverviewResults>({version,revision,state}:VersionScope, scope:S, missingPage:number) {
  const [reload,setReload]=useState(0), [error,setError]=useState('')
  const [response,setResponse]=useState<{key:string;scopeKey:string;data:OverviewResults[S]}|null>(null)
  // Editing quantities changes the draft revision. Review decisions affect released totals only when a round closes.
  const savedVersion=state==='DRAFT'||state==='RETURNED'?revision:state
  const scopeKey=[version,savedVersion,scope].join('/')
  const queryKey=[scopeKey,missingPage,reload].join('/')
  useEffect(()=>{
    const controller=new AbortController()
    setError('')
    const query=new URLSearchParams({scope,missing_page:String(missingPage)})
    api<OverviewResults[S]>('/versions/'+version+'/overview?'+query,undefined,'GET',undefined,controller.signal)
      .then(value=>{if(!controller.signal.aborted)setResponse({key:queryKey,scopeKey,data:value})})
      .catch(err=>{if(!controller.signal.aborted)setError(err.message)})
    return ()=>controller.abort()
  },[queryKey])
  return {data:response?.scopeKey===scopeKey?response.data:null,loading:response?.key!==queryKey,error,retry:()=>setReload(n=>n+1)}
}

function OverviewError({message,retry}:{message:string;retry:()=>void}) {
  return <span role="alert" className="overview-status">{systemMessage(message)} <button type="button" className="text-button" onClick={retry}>{tr('重试','Retry')}</button></span>
}

export function PlanOverviewSummary({dirty,...version}:VersionScope & {dirty:boolean}) {
  const {data,error,retry}=useOverview(version,'plan',0)
  return <section className="plan-overview-summary" aria-label={tr('计划摘要','Plan summary')}>
    <span className="overview-title"><BarChart3 size={15}/>{tr('计划摘要','Plan summary')}</span>
    {error?<OverviewError message={error} retry={retry}/>:data?<div className="overview-inline">
      <span><Ship size={14}/>{tr('海运','Sea')} <b>{freightQuantity(data,'sea')}</b></span>
      <span><Plane size={14}/>{tr('空运','Air')} <b>{freightQuantity(data,'air')}</b></span>
      <span>{data.partial_volume?tr('已核算申报方量','Known declared volume'):tr('申报方量','Declared volume')} <b>{format(data.total_m3,3)}</b> m³</span>
      {data.volume_source==='template'&&<Value data={data}/>}
      {dirty&&<small>{tr('按已保存数量','Saved quantities')}</small>}
    </div>:<span className="overview-status" role="status">{tr('正在读取…','Loading…')}</span>}
  </section>
}

export default function PlanOverview({version,round,revision,state,onLocate}:Props) {
  const [selected,setScope]=useState<Scope|null>(null), [missingPage,setMissingPage]=useState(0)
  const [basis,setBasis]=useState<'lines'|'volume'>('lines')
  const [fill,setFill]=useState<Missing|null>(null), [volume,setVolume]=useState('')
  const [saving,setSaving]=useState(false), [saveError,setSaveError]=useState('')
  const {data:progress,loading,error,retry}=useOverview({version,revision,state},'progress',missingPage)
  const scope=selected??(progress&&!progress.pending.rows&&progress.released.rows?'released':'pending')
  const data=progress?.[scope]
  const [missingKind,setMissingKind]=useState<'volume'|'price'>('volume')
  const priceOpen=missingKind==='price'
  const missingCount=data?(priceOpen?data.rows-data.price_matched:data.missing_count):0
  function toggleMissing(kind:'volume'|'price') {
    setMissingPage(missingPage && missingKind===kind ? 0 : 1)
    setMissingKind(kind)
    setFill(null)
    setSaveError('')
  }
  function chooseScope(value:Scope){
    setScope(value);setMissingPage(0);setFill(null);setSaveError('')
  }
  async function saveVolume(row:Missing) {
    setSaving(true);setSaveError('')
    try {
      await api('/versions/'+row.version_id+'/missing-volume',{code:row.code,unit_cm3:volume.trim()})
      if(data && missingPage>1 && (missingPage-1)*data.missing_page_size>=data.missing_count-1)setMissingPage(missingPage-1)
      setFill(null);retry()
    }catch(err:any){setSaveError(err.message)}finally{setSaving(false)}
  }
  const specialNames:Record<string,string>={
    maintenance:tr('保养件','Maintenance'),manual:tr('用品精品','Accessories'),small:tr('小件','Small parts'),
    dangerous:tr('危包','Dangerous goods'),no_stock:tr('不备货','Non-stock'),
  }
  const volumeTitle=scope==='released'?tr('累计已放行方量','Released volume to date'):tr('待放行方量','Volume pending release')
  const emptyMessage=scope==='released'?tr('截至本版还没有已放行物料。','No lines released through this version.')
    :state==='APPROVED'?tr('整单已通过，没有待放行物料。','Plan approved. No lines pending release.')
    :state==='REJECTED'?tr('本版未获批准，已结案。','This version was rejected and is closed.')
    :state==='VOID'?tr('计划已作废。','This plan was voided.')
    :tr('当前没有待放行物料。','No lines pending release.')
  const byVolume=basis==='volume'
  const total=data?(byVolume?Number(data.total_m3):data.rows):0
  const share=(v:number|string|null)=>total&&v!==null?format(100*Number(v)/total,1)+'%':'—'
  return <section className="plan-overview" aria-label={tr('计划概览','Plan overview')}>
    <div className="overview-details">
      <div className="overview-controls">
        <MotionGroup className="overview-switch" role="group" aria-label={tr('统计范围','Overview scope')}>
          {(['pending','released'] as const).map(key=>{
            const info=progress?.[key]
            return <button type="button" key={key} aria-pressed={scope===key} disabled={saving}
              title={key==='pending'
                ?tr('按当前保存的数量统计，逐行批准后仍需正式放行。','Based on saved quantities. Line approval alone does not release a line.')
                :tr('含历次正式放行的物料，已下单的部分也计入。','Includes all formal releases through this version, including quantities already ordered.')}
              onClick={()=>chooseScope(key)}>
              {key==='pending'?tr('待放行','Pending release'):tr('累计已放行','Released to date')}
              {info&&<b>{format(info.total_m3,3)} m³{info.partial_volume&&info.total_m3!==null&&tr('（部分）',' (partial)')}</b>}
            </button>
          })}
        </MotionGroup>
        <div className="overview-measure">
          <select aria-label={tr('分类占比依据','Classification share basis')} value={basis} disabled={!data?.rows} onChange={e=>setBasis(e.target.value as 'lines'|'volume')}>
            <option value="lines">{tr('按行数占比','Share of lines')}</option><option value="volume">{tr('按已知方量占比','Share of known volume')}</option>
          </select>
          <small>{scope==='released'?tr('截至第 '+round+' 版','Through version '+round):tr('第 '+round+' 版','Version '+round)}{data&&<> · {format(data.rows)} {tr('行','lines')}</>}</small>
        </div>
      </div>
      {error&&<OverviewError message={error} retry={retry}/>}
      {!data&&!error&&<div className="overview-status" role="status">{tr('正在读取概览…','Loading overview…')}</div>}
      {data&&(!data.rows?<p className="overview-status" role="status">{emptyMessage}</p>:<>
        <div className="overview-grid" key={basis}>
          <div className="overview-freight"><strong>{volumeTitle}{data.partial_volume&&tr('（已核算部分）',' (known portion)')}</strong>
            <div className="overview-number">{format(data.total_m3,3)} <small>m³</small></div>
            {data.volume_source==='template'&&<Value data={data}/>}
            <div><Ship size={14}/>{tr('海运','Sea')} <b>{freightQuantity(data,'sea')}</b><span>{format(data.sea_m3,3)} m³</span></div>
            <div><Plane size={14}/>{tr('空运','Air')} <b>{freightQuantity(data,'air')}</b><span>{format(data.air_m3,3)} m³</span></div>
          </div>
          {(['local_abc','material_abc'] as const).map(field=>{
            const counts=byVolume?data.abc_m3[field]:data.abc[field]
            return <div key={field} className="overview-classes" data-field={field}>
              <strong>{field==='local_abc'?tr('本地分类','Local classification'):tr('物料分类','Material classification')}</strong>
              <AbcBar counts={counts} total={total}/>
              {byVolume&&!total?<small>{tr('暂无可计算占比的方量','No known volume to compare')}</small>:
                <ul>{distribution(counts).map(([label,value])=><li key={label}>
                  <i data-class={label}/><b>{classLabel(label)}</b><span>{byVolume?format(value,3)+' m³':format(value)}</span><small>{share(value)}</small>
                </li>)}</ul>}
            </div>
          })}
          <div className="overview-tags"><strong title={tr('同一行可有多个审核标记','A line can have multiple review tags.')}>{tr('特殊物料标记','Special material tags')}</strong>
            {Object.keys(data.special).length?<ul>{Object.entries(specialNames).filter(([key])=>data.special[key]).map(([key,label])=>
              <li key={key}>{label}<b>{byVolume?format(data.special_m3[key],3)+' m³':data.special[key]+' '+tr('行','lines')}</b><small>{share(byVolume?data.special_m3[key]:data.special[key])}</small></li>)}</ul>:<small>{tr('无特殊标记','No special tags')}</small>}
          </div>
        </div>
        <div className="overview-coverage">
          {data.volume_source==='template'&&<small>{tr('计划模板','Plan workbook')}</small>}
          <span>{tr('已匹配包装体积','Packed volume matched')} <b>{data.matched}/{data.rows}</b> {tr('行','lines')}</span>
          {data.invalid_qty_rows>0&&<span>{tr('数量待核','Check quantities')} <b>{data.invalid_qty_rows}</b> {tr('行','lines')}</span>}
          {data.source_from&&<small>{tr('主数据','Master data')} {data.source_from}{data.source_to!==data.source_from?' – '+data.source_to:''}</small>}
          {data.missing_count>0&&<button type="button" className="text-button" aria-expanded={!priceOpen&&missingPage>0} disabled={saving}
            onClick={()=>toggleMissing('volume')}>{tr('缺包装体积','Missing packed volume')} {data.missing_count}</button>}
          {data.volume_source==='template'&&<>
            <span>{tr('已匹配价格','Price matched')} <b>{data.price_matched}/{data.rows}</b> {tr('行','lines')}</span>
            {data.price_matched<data.rows&&<button type="button" className="text-button" aria-expanded={priceOpen&&missingPage>0}
              onClick={()=>toggleMissing('price')}>{tr('缺价格','Missing price')} {data.rows-data.price_matched}</button>}
          </>}
        </div>
        {missingPage>0&&loading&&!error&&<div className="overview-status" role="status">{tr('正在读取明细…','Loading lines…')}</div>}
        {missingPage>0&&!loading&&missingCount>0&&<div className="overview-missing">
          {data.volume_source==='template'&&<small>{priceOpen
            ?tr('在计划工作簿「价格」表 M 列填写单件 FOB 价格（USD），保存后导入草稿。','Enter unit FOB in USD in column M on the 价格 sheet, then reimport the workbook into a draft.')
            :tr('在计划工作簿「体积」表 AM 列填写单件体积（cm³），保存后导入草稿。','Enter unit volume in cm³ in column AM on the 体积 sheet, then reimport the workbook into a draft.')}</small>}
          {(priceOpen?data.missing_prices:data.missing).map(row=><div className="overview-missing-row" key={row.version_id+'/'+row.code}>
            <button type="button" className="text-button" disabled={saving} onClick={()=>onLocate(row)}>{row.code}</button><span>{row.name}</span>
            {data.can_fill&&fill?.code!==row.code&&<button type="button" className="text-button" disabled={saving} onClick={()=>{setFill(row);setVolume('');setSaveError('')}}>{tr('补录','Add volume')}</button>}
            {fill?.code===row.code&&<form onSubmit={e=>{e.preventDefault();void saveVolume(row)}}>
              <label>{tr('单件体积','Unit volume')} <input aria-label={tr('单件体积','Unit volume')} type="number" step="any" required value={volume} onChange={e=>setVolume(e.target.value)}/> cm³</label>
              <small>{tr('全欧共用，自 ','Europe-wide from ')}{row.as_of}</small>
              <button type="submit" className="text-button" disabled={saving||!(Number(volume)>0)}>{tr('保存','Save')}</button>
              <button type="button" className="text-button" disabled={saving} onClick={()=>setFill(null)}>{tr('取消','Cancel')}</button>
              {saveError&&<span role="alert">{systemMessage(saveError)}</span>}
            </form>}
          </div>)}
          {missingCount>data.missing_page_size&&<div className="overview-missing-pages">
            <button type="button" className="icon-button" aria-label={tr('上一页','Previous page')} disabled={saving||missingPage<=1} onClick={()=>{setFill(null);setMissingPage(n=>n-1)}}><ChevronLeft size={15}/></button>
            {missingPage} / {Math.ceil(missingCount/data.missing_page_size)}
            <button type="button" className="icon-button" aria-label={tr('下一页','Next page')} disabled={saving||missingPage*data.missing_page_size>=missingCount} onClick={()=>{setFill(null);setMissingPage(n=>n+1)}}><ChevronRight size={15}/></button>
          </div>}
        </div>}
      </>)}
    </div>
  </section>
}
