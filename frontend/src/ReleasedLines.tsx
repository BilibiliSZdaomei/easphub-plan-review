import {FreightLine,type Totals} from './QuantityImpact'
import {useState,useEffect} from 'react'
import OrderDesk from './orders/OrderDesk'
import FileDownloadLink from './FileDownloadLink'
import {BASE,api} from './api'
import {getLanguage,tr} from './i18n'

type Round={id:string;seq:number;state:string}
export default function ReleasedLines({batch,version,remaining,revise,onOrdersChanged}:{onOrdersChanged:()=>void;revise?:()=>void;batch:{id:string;number:string;current_id:string;versions:Round[];released_count:number};version:string;remaining:number}) {
  const rounds=batch.versions.filter(v=>v.state==='RELEASED_WITH_RETURNS'||v.id===batch.current_id&&v.state==='APPROVED')
  const [ordersOpen,setOrdersOpen]=useState(false)
  const [choice,setChoice]=useState<string|null>(null)
  const selected=choice??(rounds.find(v=>v.id===version)||rounds[0])?.id??''
  const query=new URLSearchParams({version_id:selected,lang:getLanguage()})
  type Summary={total:Totals;rounds:(Totals&{id:string;version:number})[]}
  const [report,setReport]=useState<{q:string;data?:Summary} | null>(null)
  const path='/batches/'+batch.id+'/release-summary?version_id='+encodeURIComponent(selected)
  useEffect(()=>{
    const ctrl=new AbortController()
    api<Summary>(path,undefined,'GET',undefined,ctrl.signal).then(data=>{if(!ctrl.signal.aborted)setReport({q:path,data})}).catch(()=>{if(!ctrl.signal.aborted)setReport({q:path})})
    return ()=>ctrl.abort()
  },[path,batch.released_count])
  const data=report?.q===path?report.data:null
  const scope=selected?'V'+rounds.find(v=>v.id===selected)?.seq:'All'
  return <div className="release-banner"><strong>{tr(`累计放行备料 ${batch.released_count} 行`,`${batch.released_count} lines released to date`)}</strong>
    {remaining>0&&<span>{tr(`本轮待修改 ${remaining} 行`,`${remaining} lines to revise`)}</span>}
    {rounds.length===1&&<span>{tr(`第 ${rounds[0].seq} 版放行`,`Version ${rounds[0].seq} release`)}</span>}
    {rounds.length>1&&<select aria-label={tr('备料清单范围','Release list scope')} value={selected} onChange={e=>setChoice(e.target.value)}>
      {rounds.map(v=><option value={v.id} key={v.id}>{tr(`第 ${v.seq} 版放行`,`Version ${v.seq} release`)}</option>)}<option value="">{tr('历次放行汇总','All releases')}</option></select>}
    {rounds.length>1&&selected===rounds[0].id&&data&&<span>{scope}{tr(' 新增放行 ', ' newly released ')}{data.total.rows}{tr(' 行',' rows')}</span>}
    <button type="button" className="text-button" onClick={()=>setOrdersOpen(true)}>{tr('下单管理','Order tracking')}</button>
    {ordersOpen&&<OrderDesk batch={batch.id} version={selected||undefined} close={()=>setOrdersOpen(false)} changed={onOrdersChanged}/>}
    <FileDownloadLink className="text-button" filename={'Released_'+batch.number+'_'+scope+'.xlsx'} iconSize={14} href={BASE+'/batches/'+batch.id+'/released.xlsx?'+query}>{tr('导出备料清单','Export released lines')}</FileDownloadLink>
    {remaining>0&&revise&&<button type="button" onClick={revise} className="text-button">{tr('修改退回行','Revise returned lines')}</button>}
    <div className="qa-release">
     {data?<><FreightLine title={batch.number+' · '+scope+' · '+data.total.rows+' '+tr('行','lines')} data={selected?data.rounds[0]||data.total:data.total}/>
       {!selected&&<details><summary>{tr('按放行版次查看，避免重复备料','Check releases to avoid duplicate orders')}</summary>
        {data.rounds.map(r=><FreightLine key={r.id} title={'V'+r.version+' · '+r.rows} data={r}/>)}</details>}
     </>:report?.q===path?<span>{tr('汇总暂不可用，请核对清单','Summary unavailable. Check the workbook.')}</span>:null}
    </div>
  </div>
}
