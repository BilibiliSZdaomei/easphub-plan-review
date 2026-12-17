import {systemText,tr} from './i18n'
import {useRef} from 'react'
import {Minus,Plus} from 'lucide-react'

const specialGroups:Record<string,string> = {'小件':'small','保养件':'maintenance','危包':'dangerous','用品精品':'manual','不备货':'no_stock'}

export function materialMarks(row:any) {
  const {override,matched_keywords}=row.result
  const special: {key:string;label:string;basis:string}[] = []
  const sizes: string[] = []
  for(const tag of row.material_tags ?? []) {
    const key = Object.hasOwn(specialGroups,tag) ? specialGroups[tag] : undefined
    if(!key) { sizes.push(tag); continue }
    special.push({
      key, label:systemText(tag),
      basis:override?tr('按物料号核定','Assigned by material number'):tr('命中词','Matched terms')+' · '+(matched_keywords?.[key] ?? []).join('、')
    })
  }
  const size = sizes.join('、')
  const highlighted = sizes.some(tag => /(?:大金额|高单价|大体积|高金额|高价值)/.test(tag) && !/^(?:非|不属于|不是|无)/.test(tag))
  return {special,size,highlighted}
}

export function PlanQuantity({value,step,disabled,edited,label,onChange,fallback,hint}:{
  value:string|number;step:string|number;disabled:boolean;edited:boolean;label:string;onChange:(value:string)=>void;fallback?:string;hint?:string
}) {
  const input=useRef<HTMLInputElement>(null)
  function adjust(up:boolean) {
    if(!input.current) return
    if(input.current.value==='' && fallback!=null) input.current.value=String(fallback)
    if(up) input.current.stepUp()
    else input.current.stepDown()
    onChange(input.current.value)
  }
  return <div className={'plan-quantity'+(edited?' edited':'')}>
    <button type="button" aria-label={systemText("减少 ")+label} title={systemText("减少一个订货步长")} disabled={disabled || Number(value==='' ? fallback??0 : value)<=0} onClick={()=>adjust(false)}><Minus size={12}/></button>
    <input ref={input} className="quantity-input" aria-label={label} disabled={disabled}
      placeholder={fallback!=null?'—':undefined} aria-keyshortcuts="Enter Shift+Enter" title={hint??tr('回车到下一行，Shift + 回车到上一行','Enter for next row, Shift + Enter for previous row')}
      onBlur={() => { if (edited && value==='' && fallback!=null) onChange(String(fallback)) }}
      type="number" min="0" step={Number(step)>0?step:1} value={value} onChange={e=>onChange(e.target.value)}/>
    <button type="button" aria-label={systemText("增加 ")+label} title={systemText("增加一个订货步长")} disabled={disabled} onClick={()=>adjust(true)}><Plus size={12}/></button>
  </div>
}
