import {useId} from 'react'
import {systemText, tr} from './i18n'
import './rejection-reason.css'

const presets = [
  ['建议减少补货量', 'Reduce the replenishment quantity'],
  ['建议增加补货量', 'Increase the replenishment quantity'],
  ['现有库存或在途充足', 'Stock on hand or in transit is sufficient'],
  ['需求依据不足', 'More demand evidence needed'],
  ['请核对基础数据', 'Check the source data'],
] as const

const limit = 2000

export default function RejectionReasonEditor({value, onChange, disabled = false}:{
  value:string
  onChange:(value:string)=>void
  disabled?:boolean
}) {
  const inputId = useId()
  // A preset occupies the first line. Only replace that line when changing chips.
  const newline = value.indexOf('\n')
  const firstLine = newline < 0 ? value : value.slice(0, newline)
  const active = presets.find(([zh,en]) => firstLine === zh || firstLine === en)
  const custom = active ? (newline < 0 ? '' : value.slice(newline + 1)) : value
  return <div className="rejection-reason-editor">
    <div className="rejection-reason-heading">
      <label htmlFor={inputId}>{systemText('不批准原因（选填）')}</label>
      {value.length > 0 && <button type="button" className="text-button" disabled={disabled} onClick={()=>onChange('')}>
        {tr('清空原因','Clear reason')}
      </button>}
    </div>
    <div className="rejection-reason-options" role="group" aria-label={tr('常用不批准原因','Common rejection reasons')}>
      {presets.map(preset=>{
        const label = tr(preset[0],preset[1])
        const selected = preset === active
        const next = selected ? custom : (custom ? label + '\n' + custom : label)
        return <button key={preset[0]} type="button" aria-pressed={selected} disabled={disabled || next.length > limit}
          onClick={()=>onChange(next)}>{label}</button>
      })}
    </div>
    <textarea id={inputId} value={value} rows={2} disabled={disabled} maxLength={limit}
      placeholder={tr('也可以直接填写原因','Or enter a reason')}
      onChange={event=>onChange(event.target.value)}/>
  </div>
}
