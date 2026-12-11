import {useState} from 'react'
import {Plane, Ship} from 'lucide-react'
import {fmt} from './api'
import {getLanguage,tr} from './i18n'
import {type WorkReport} from './workRecordFields'

function volume(value:string|null){
  return value===null?'—':new Intl.NumberFormat(getLanguage(),{maximumFractionDigits:6}).format(Number(value))
}

export default function WorkVolume({data,planner,combined=false,onMissing}:{data:WorkReport;planner:boolean;combined?:boolean;onMissing:(stage:string)=>void}){
  const [selection,setSelection]=useState('')
  const stage=data.volume[selection]?selection:(planner||(combined&&data.volume.first.rows>0))?'first':'review'
  const v=data.volume[stage]
  const names:Record<string,string>={first:tr('首次申报','First submission'),resubmitted:tr('重新申报','Resubmission'),review:tr('已复审','Reviewed'),released:tr('已放行','Released')}
  const titles:Record<string,string>={first:tr('首次申报方量','Initially submitted volume'),resubmitted:tr('重新申报方量','Resubmitted volume'),review:tr('已审方量','Reviewed volume'),released:tr('已放行方量','Released volume')}
  const total=Number(v.total),known=total>0&&v.sea!==null&&v.air!==null
  return <section className="panel work-block work-volume"><header><h2>{combined?tr('申报与审核方量','Submission and review volume'):planner?tr('计划方量','Plan volume'):tr('审核方量','Review volume')}</h2>
    <select aria-label={tr('方量阶段','Volume stage')} value={stage} onChange={e=>setSelection(e.target.value)}>{Object.keys(data.volume).map(k=><option key={k} value={k}>{names[k]}</option>)}</select></header>
    <div className="work-volume-head"><div><span>{titles[stage]}{v.partial&&tr('（仅计可核算部分）',' (known portion)')}</span><strong>{volume(v.total)} <small>m³</small></strong></div></div>
    <div className="work-volume-bar" aria-hidden="true">{known&&<><i style={{width:100*Number(v.sea)/total+'%'}}/><i style={{width:100*Number(v.air)/total+'%'}}/></>}</div>
    <div className="work-freight"><div><span><Ship/>{tr('海运','Sea')}</span><b>{volume(v.sea)} <small>m³</small></b></div><div><span><Plane/>{tr('空运','Air')}</span><b>{volume(v.air)} <small>m³</small></b></div></div>
    <div className="work-volume-foot"><span>{tr('已匹配包装体积','Packed volume matched')} <b>{fmt(v.matched)} / {fmt(v.rows)}</b> {tr('行','lines')}</span>{v.rows>v.matched&&<button type="button" className="work-drill" onClick={()=>onMissing(stage)}>{tr(`查看缺体积的 ${fmt(v.rows-v.matched)} 行`,`View ${fmt(v.rows-v.matched)} lines missing volume`)}</button>}</div>
  </section>
}
