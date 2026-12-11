import {fmt} from './api'
import {tr} from './i18n'
import type {CountMap,WorkRole} from './workRecordFields'

type Figure={label:string;value:number;unit:string;description?:string}

export default function WorkFigures({counts:c,role}:{counts:CountMap;role:WorkRole}){
  const combined=role==='combined', planner=role==='planner'
  const plans=tr('份','plans'), lines=tr('行','lines')
  const figures:Figure[]=[]
  if(planner||combined){
    figures.push(
      {label:tr('已提交计划','Plans submitted'),value:combined?c.submitted_plans:c.plans,unit:plans},
      {label:tr('首次提交','First submissions'),value:c.first,unit:lines})
  }
  if(!planner){
    if(!combined)figures.push({label:tr('参与复审的计划','Plans reviewed'),value:c.plans,unit:plans})
    figures.push({label:tr('已复审','Reviewed'),value:c.review,unit:lines})
  }
  figures.push({label:tr('已放行','Released'),value:c.released,unit:lines,
    description:combined?tr('统计所选范围内已正式放行的物料行。同一行只计一次。','Formally released lines in this scope. Each line is counted once.'):undefined})
  if(planner||combined)figures.push({label:tr('待修改','Awaiting revision'),value:c.fix,unit:lines})
  if(!planner)figures.push({label:tr('待复审','Awaiting review'),value:c.pending,unit:lines})
  return <dl className="work-figures" data-wide={combined} aria-label={tr('工作量','Workload')}>
    {figures.map(f=><div key={f.label} title={f.description}><dt>{f.label}</dt><dd>{fmt(f.value)} <small>{f.unit}</small></dd></div>)}
  </dl>
}
