import { MotionGroup } from '../MotionGroup'
import { ChevronDown, ListFilter, X } from 'lucide-react'
import { systemText, tr } from '../i18n'
import { PurposePicker } from '../Workflow'
import { ToolMenu } from './ToolMenu'

type Tab = (number | string)[]
type Group = { reviewed: number; pending: number }

type Props = {
  tabs: Tab[]
  groups?: Record<string, Group>
  reviewing: boolean
  selected: string
  busy: boolean
  onSelect: (key: string) => void
}

export function PlanFilters({ tabs, groups, reviewing, selected, busy, onSelect }: Props) {
  const labels = { reviewed: tr('已审', 'Reviewed'), pending: tr('待审', 'Pending') }
  const options = tabs.map(([id, title, total]) => {
    const key = String(id)
    const progress = groups?.[key] ?? { reviewed: 0, pending: 0 }
    const count = reviewing ? progress.reviewed + progress.pending : Number(total)
    return { key, label: key === 'pending' ? labels.pending : String(title), progress, count }
  })
  const extras: Record<string, string> = {
    ERROR: systemText('数据错误'),
    air: systemText('包含空运'),
    modified: systemText('已修改'),
    'abc:A': systemText('物料分类 A'),
    'abc:B': systemText('物料分类 B'),
    'abc:C': systemText('物料分类 C'),
  }
  const primary = [
    'all',
    reviewing ? 'pending' : options.some((t) => t.key === 'returned') ? 'returned' : 'unexplained',
    'attention',
  ]
  const [category, stage] = selected.split('/')
  const quick = primary.map((key) => options.find((t) => t.key === key)).filter((t) => t !== undefined)
  const active = quick.find((t) => t.key === selected)
  const current =
    selected === 'reviewed'
      ? labels.reviewed
      : selected.startsWith('any:')
        ? tr('组合待审', 'Combined')
        : extras[selected] ||
          [options.find((t) => t.key === category)?.label, labels[stage as keyof Group]]
            .filter(Boolean)
            .join(' · ')
  return (
    <div className="plan-filters" data-usage-target="filter">
      <MotionGroup className="plan-shortcuts" role="group" aria-label={tr('常用筛选', 'Quick filters')}>
        {quick.map(({ key, label, count }) => (
          <button
            type="button"
            key={key}
            disabled={busy}
            aria-pressed={selected === key}
            onClick={() => onSelect(key === selected ? 'all' : key)}
          >
            {label}
            <span>{count}</span>
          </button>
        ))}
      </MotionGroup>
      <div className="plan-filter-choice">
        <ToolMenu
          label={tr('筛选物料', 'Filter materials')}
          kind="filters"
          disabled={busy}
          active={!active}
          trigger={
            <>
              <ListFilter size={16} />
              <span>{active ? tr('筛选', 'Filter') : current}</span>
              <ChevronDown size={13} />
            </>
          }
        >
          {(close) => {
            function choose(key: string) {
              close()
              onSelect(key)
            }
            return (
              <>
                <div
                  className="filter-matrix"
                  data-review={reviewing}
                  role="group"
                  aria-label={tr('物料状态', 'Material status')}
                >
                  <div className="filter-matrix-head">
                    <span>{tr('物料状态', 'Status')}</span>
                    <span>{tr('合计', 'Total')}</span>
                    {reviewing && (
                      <>
                        <span>{labels.reviewed}</span>
                        <span>{labels.pending}</span>
                      </>
                    )}
                  </div>
                  {options
                    .filter((t) => t.key !== 'pending')
                    .map(({ key, label, progress, count }) => (
                      <div className="filter-matrix-row" key={key}>
                        <button
                          className="review-category-total"
                          aria-pressed={selected === key}
                          disabled={busy}
                          onClick={() => choose(key)}
                        >
                          <span>{label}</span>
                          <b>{count}</b>
                        </button>
                        {reviewing &&
                          (['reviewed', 'pending'] as const).map((which) => {
                            const code = key === 'all' ? which : key + '/' + which
                            const pressed = selected === code || selected === key + '/' + which
                            return (
                              <button
                                key={which}
                                data-stage={which}
                                aria-label={label + ' · ' + labels[which] + ' ' + progress[which]}
                                aria-pressed={pressed}
                                disabled={busy || (!progress[which] && !pressed)}
                                onClick={() => choose(pressed ? key : code)}
                              >
                                {progress[which]}
                              </button>
                            )
                          })}
                      </div>
                    ))}
                </div>
                <div className="plan-filter-extras">
                  {Object.entries(extras).map(([key, label]) => (
                    <button
                      type="button"
                      key={key}
                      aria-pressed={selected === key}
                      onClick={() => choose(selected === key ? 'all' : key)}
                      disabled={busy}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                {reviewing && <PurposePicker selected={selected} disabled={busy} change={onSelect} />}
              </>
            )
          }}
        </ToolMenu>
        {!active && (
          <button
            type="button"
            className="filter-cancel"
            disabled={busy}
            title={tr('清除状态筛选', 'Clear status filter')}
            aria-label={tr('清除状态筛选', 'Clear status filter')}
            onClick={() => onSelect('all')}
          >
            <X size={14} />
          </button>
        )}
      </div>
    </div>
  )
}
