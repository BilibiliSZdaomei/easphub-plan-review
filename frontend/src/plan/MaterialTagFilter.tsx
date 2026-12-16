import { Check } from 'lucide-react'
import { systemText, tr } from '../i18n'

export type TagOption = { value: string; count: number }
export function tagLabel(tag: string) {
  return tag ? systemText(tag) : tr('无标签', 'Untagged')
}

type Props = {
  loading: boolean
  failed: boolean
  options: TagOption[]
  tags: string[]
  matchAll: boolean
  onChange: (tags: string[], matchAll: boolean) => void
}

export function MaterialTagFilter({ options, tags, matchAll, onChange, loading, failed }: Props) {
  const selected = new Set(tags)
  const available = options.map(o => o.value).filter(Boolean)
  const counts = new Map(options.map(o => [o.value, o.count]))
  // Keep selected labels removable if another column now excludes every match.
  for (const tag of tags) if (!counts.has(tag)) counts.set(tag, 0)
  const canCombine = tags.length > 1 && !selected.has('')
  const title = tr('特殊物料', 'Material tags')
  return (
    <div role="group" aria-label={title} className="material-tag-filter">
      <div className="tag-filter-head">
        <strong>{title}</strong>
        {canCombine && (
          <div className="filter-modes" role="group" aria-label={tr('标签关系', 'Match tags')}>
            <button type="button" aria-pressed={!matchAll} onClick={() => onChange(tags, false)}>
              {tr('任一满足', 'Any')}
            </button>
            <button type="button" aria-pressed={matchAll} onClick={() => onChange(tags, true)}>
              {tr('同时满足', 'All')}
            </button>
          </div>
        )}
        {tags.length > 0
          ? <button type="button" className="text-button" onClick={() => onChange([], false)}>{tr('清空标签', 'Clear tags')}</button>
          : available.length > 0 && <button type="button" className="text-button" onClick={() => onChange(available, false)}>{tr('全选标签', 'Select all tags')}</button>}
      </div>
      <div className="tag-filter-options">
        {Array.from(counts, ([tag, count]) => {
          const active = selected.has(tag)
          const label = tagLabel(tag)
          return (
            <button type="button" key={tag} aria-pressed={active} title={label} onClick={() => {
              const next = active ? tags.filter(v => v !== tag) : [...tags, tag]
              onChange(next, matchAll && next.length > 1 && !next.includes(''))
            }}>
              {active && <Check size={13} aria-hidden="true" />}
              <span>{label}</span><small>{count}</small>
            </button>
          )
        })}
        {!counts.size && !failed && <small className="muted">{loading ? tr('正在读取…','Loading…') : tr('当前范围内没有物料', 'No items in this selection')}</small>}
      </div>
    </div>
  )
}
