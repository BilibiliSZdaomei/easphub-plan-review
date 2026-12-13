import { useState } from 'react'
import {
  Boxes,
  ChartNoAxesCombined,
  ChevronDown,
  Handshake,
  ListChecks,
  PackageCheck,
  SlidersHorizontal,
} from 'lucide-react'
import { tr as t } from './i18n'
import { tagKeys } from './workRecordFields'
import { title, type Choices, type Lens, type Query } from './insightFields'
import './work-analysis.css'

type Choose = (v: Lens) => void
const icons = {
  materials: Boxes,
  rules: ListChecks,
  collaboration: Handshake,
  experience: ChartNoAxesCombined,
  outcomes: PackageCheck,
}
export function AnalysisTabs({
  team,
  selected,
  choose,
}: {
  team: boolean
  selected: string
  choose: Choose
}) {
  const tabs = (Object.keys(icons) as (keyof typeof icons)[]).slice(0, team ? 5 : 3)
  return tabs.map((key) => {
    const Icon = icons[key]
    return (
      <button
        key={key}
        aria-pressed={key === selected || (selected === 'versions' && key === 'experience')}
        onClick={() => choose(key)}
      >
        <Icon size={16} />
        {title(key)}
      </button>
    )
  })
}

type Filters = Query & { tag: string; local: string; material: string }
export function AnalysisFilters({
  team,
  filters,
  patch,
  choices,
}: {
  team: boolean
  filters: Filters
  patch: (q: Partial<Filters>) => void
  choices?: Choices
}) {
  const [open, set] = useState(false)
  const reset = {
    warehouse: '',
    size: '',
    standard: '',
    ...(team ? { tag: '', material: '', local: '' } : {}),
  }
  const settings = Object.keys(reset) as (keyof typeof reset)[]
  const count = settings.filter((k) => filters[k]).length
  const values = {
    warehouse: choices?.warehouses,
    standard: choices?.standards,
    size: ['small', 'medium', 'large'],
    tag: ['ordinary', ...tagKeys],
    local: choices?.local,
    material: choices?.material,
  }
  const sizes: Record<string, string> = { small: '1–50', medium: '51–200', large: '201+' }
  return (
    <div className="wi-filters">
      <button className="wi-link" aria-expanded={open} onClick={() => set(!open)}>
        <SlidersHorizontal size={14} />
        {t('对比条件', 'Compare within')}
        {count ? ' · ' + count : ''}
        <ChevronDown size={13} />
      </button>
      {!open &&
        settings.map(
          (k) =>
            filters[k] && (
              <button className="wi-tag" key={k} onClick={() => patch({ [k]: '' })}>
                {k === 'size' ? sizes[filters[k]!] : title(filters[k]!)} ×
              </button>
            ),
        )}
      {open &&
        settings.map((k) => {
          const name = k === 'size' ? t('每版行数', 'Round size') : k === 'tag' ? title('tags') : title(k)
          return (
            <select
              key={k}
              aria-label={name}
              value={filters[k] || ''}
              onChange={(e) => patch({ [k]: e.target.value })}
            >
              <option value="">{name}</option>
              {Array.from(new Set([...(values[k] || []), filters[k]])).map(
                (v) =>
                  v && (
                    <option key={v} value={v}>
                      {k === 'size' ? sizes[v] : title(v)}
                    </option>
                  ),
              )}
            </select>
          )
        })}
      {open && !!count && (
        <button className="wi-link" onClick={() => patch(reset)}>
          {t('重置', 'Reset')}
        </button>
      )}
    </div>
  )
}
