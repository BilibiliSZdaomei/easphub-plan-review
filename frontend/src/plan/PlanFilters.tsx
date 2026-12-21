import { useState } from 'react'
import { ChevronDown, ListFilter, X } from 'lucide-react'
import { systemText, tr } from '../i18n'
import { remember, saved } from '../preferences'
import { PurposePicker } from '../Workflow'
import { ToolMenu } from './ToolMenu'
import { FilterPinEditor, FilterShortcuts, ReviewStageButtons } from './FilterShortcuts'
import {
  pinKey,
  pinLayout,
  readPins,
  shortcutActive,
  updatePins,
  type FilterPins,
  type ReviewProgress,
  type Shortcut,
} from './filterPins'

type Tab = (number | string)[]

type Props = {
  owner: string
  tabs: Tab[]
  groups?: Record<string, ReviewProgress>
  reviewing: boolean
  selected: string
  busy: boolean
  onSelect: (key: string) => void
}

export function PlanFilters({ owner, tabs, groups, reviewing, selected, busy, onSelect }: Props) {
  const storage = pinKey(owner, reviewing)
  const [pins, setPins] = useState(() => readPins(saved(storage)))
  function savePins(next: FilterPins) {
    setPins(next)
    remember(storage, JSON.stringify(next))
  }
  const labels = { reviewed: tr('已审', 'Reviewed'), pending: tr('待审', 'Pending') }
  function shortcut(key: string, label: string, total?: number): Shortcut {
    if (!reviewing) return { key, label, count: total }
    if (key === 'pending' || key === 'reviewed') {
      return { key, label: labels[key], count: groups?.all?.[key] ?? 0 }
    }
    const progress = groups?.[key] ?? { reviewed: 0, pending: 0 }
    return { key, label, progress, count: progress.reviewed + progress.pending }
  }
  const options = tabs.map(([id, title, total]) => shortcut(String(id), String(title), Number(total)))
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
    'feedback',
    'attention',
  ]
  const [category, stage] = selected.split('/')
  const shortcuts: Shortcut[] = [...options]
  if (reviewing) shortcuts.push(shortcut('reviewed', labels.reviewed))
  for (const [key, label] of Object.entries(extras)) shortcuts.push(shortcut(key, label))
  const { choices, pinned, visible, extraCount } = pinLayout(shortcuts, primary, pins)
  const active = visible.some((t) => shortcutActive(t, selected))
  const current = selected.startsWith('any:')
    ? tr('组合待审', 'Combined')
    : [shortcuts.find((t) => t.key === category)?.label, labels[stage as keyof ReviewProgress]]
        .filter(Boolean)
        .join(' · ')
  const layout = pins.folded ? 'folded' : visible.length > 6 ? 'wide' : 'inline'
  return (
    <div
      className="plan-filters"
      data-usage-target="filter"
      data-review={reviewing || undefined}
      data-pins={extraCount ? layout : reviewing ? 'base' : undefined}
    >
      <FilterShortcuts
        items={visible}
        extraCount={extraCount}
        selected={selected}
        busy={busy}
        onSelect={onSelect}
        folded={pins.folded}
        onFold={() => savePins({ ...pins, folded: !pins.folded })}
      />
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
                <FilterPinEditor
                  choices={choices}
                  pinned={pinned}
                  primary={primary}
                  onApply={(checked) => {
                    savePins(updatePins(pins, choices, primary, checked))
                    close()
                  }}
                />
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
                        {progress && (
                          <ReviewStageButtons
                            category={key}
                            label={label}
                            progress={progress}
                            selected={selected}
                            busy={busy}
                            onSelect={choose}
                          />
                        )}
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
