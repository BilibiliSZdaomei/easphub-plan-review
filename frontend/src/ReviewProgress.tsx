import {tr} from './i18n'
import {Check,Clock3} from 'lucide-react'
import './review-progress.css'

type Group = {reviewed:number;pending:number}
type Tab = (string|number)[]

export function ReviewProgress({reviewed,total}:{reviewed:number;total:number}) {
  const raw=total?100*reviewed/total:0
  const percentage=raw>0&&raw<0.1?'<0.1':raw>99.9&&reviewed<total?'>99.9':String(Math.round(raw*10)/10)
  const label=tr(`已复审 ${reviewed}/${total} 行`,`Reviewed ${reviewed}/${total} lines`)
  return <div className="review-progress-meter" title={tr(`剩余 ${total-reviewed} 行`,`${total-reviewed} remaining`)}>
    <span>{label}</span><progress aria-label={label} value={reviewed} max={total||1}/><strong>{percentage}%</strong>
  </div>
}

export function ReviewTabs({tabs,groups,selected,busy,onSelect}:{tabs:Tab[];groups?:Record<string,Group>;selected:string;busy:boolean;onSelect:(key:string)=>void}) {
  const [category,suffix]=selected.split('/')
  const activeCategory=category==='reviewed'?'all':category
  const activeStage=category==='reviewed'?'reviewed':suffix
  const labels={reviewed:tr('已审','Reviewed'),pending:tr('待审','Pending')}
  return <div className="review-filters" data-usage-target="filter">
    <div className="review-categories" role="group" aria-label={tr('物料状态','Material status')}>
      {tabs.map(([id,label,total])=>{
        const key=String(id)
        const progress=groups?.[key]??{reviewed:0,pending:0}
        const count=groups?progress.reviewed+progress.pending:total
        const active=activeCategory===key
        return <div key={key} className="review-category" data-active={active||undefined}>
          <button type="button" className="review-category-total" disabled={busy}
            aria-pressed={active&&!activeStage} onClick={()=>onSelect(key)}>
            <span>{label}</span><b>{count}</b>
          </button>
          {groups&&<div className="review-stages">
            {(['reviewed','pending'] as const).map(stage=>{
              const pressed=active&&activeStage===stage
              const name=`${label} · ${labels[stage]} ${progress[stage]}`
              const Icon=stage==='reviewed'?Check:Clock3
              return <button key={stage} type="button" data-stage={stage} aria-label={name} title={name}
                aria-pressed={pressed} disabled={busy||(!progress[stage]&&!pressed)}
                onClick={()=>onSelect(pressed?key:key+'/'+stage)}>
                <Icon size={12} strokeWidth={stage==='reviewed'?2.5:2} aria-hidden="true"/>
                {key==='all'&&<span>{labels[stage]}</span>}<b>{progress[stage]}</b>
              </button>
            })}
          </div>}
        </div>
      })}
    </div>
  </div>
}

