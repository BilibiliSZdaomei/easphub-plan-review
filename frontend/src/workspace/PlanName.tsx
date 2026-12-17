import { useId, useState } from 'react'
import { localDay } from '../api'
import { tr } from '../i18n'
import './planner.css'

const standard = 'AB类补货'

export function usePlanName(market: string, planner: string) {
  const [kind, setKind] = useState(standard)
  const [custom, setCustom] = useState('')
  const [day] = useState(() => localDay(new Date().toISOString()))
  const type = (kind || custom).trim()
  const title = type && market ? [type, day.replaceAll('-', ''), market, planner.trim()].join('-') : ''
  return {
    kind, setKind, custom, setCustom, title,
    dirty: kind !== standard || !!custom,
    valid: !!title && Array.from(title).length <= 120,
    fields: { replenishment_type: type, plan_date: day, title },
  }
}

export function PlanName({ name, busy }: { name: ReturnType<typeof usePlanName>; busy: boolean }) {
  const customTypeId = useId()
  const tooLong = !!name.title && !name.valid
  return (
    <div className="plan-name-fields">
      <label>
        {tr('补货类型', 'Replenishment type')}
        <select value={name.kind} disabled={busy} onChange={(e) => name.setKind(e.target.value)}>
          <option value={standard}>{tr(standard, 'AB replenishment')}</option>
          <option value="全量补货">{tr('全量补货', 'Full replenishment')}</option>
          <option value="">{tr('自定义', 'Custom')}</option>
        </select>
      </label>
      {!name.kind && (
        <label className="plan-custom-type">
          <span id={customTypeId}>{tr('自定义补货类型', 'Custom type')}</span>
          <input required value={name.custom} disabled={busy} maxLength={120}
            aria-labelledby={customTypeId} aria-describedby={customTypeId + '-hint'}
            placeholder={tr('这里只需要写补货类型', 'Enter only the replenishment type')}
            onChange={(e) => name.setCustom(e.target.value)} />
          <small id={customTypeId + '-hint'}>
            {tr('日期、市场、姓名会自动补充到计划名称，不用手写', 'The date, market and your name are added to the plan name automatically.')}
          </small>
        </label>
      )}
      <div className="plan-name-preview">
        <span>{tr('计划名称', 'Plan name')}</span>
        <output aria-label={tr('计划名称', 'Plan name')}>
          {name.title || (name.kind || name.custom.trim()
            ? tr('选择仓库后自动生成', 'Choose a warehouse to generate the name')
            : tr('请输入补货类型', 'Enter a replenishment type'))}
        </output>
        {tooLong && <small role="alert">{tr('计划名称超过 120 字，请缩短补货类型', 'Shorten the type to keep the name within 120 characters.')}</small>}
      </div>
    </div>
  )
}
