import { Check, ChevronDown, Eye, EyeOff, Pin, PinOff, RotateCcw, Search, Slash, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { getLanguage, systemText, tr } from '../i18n'
import { Modal } from '../ui'
import { sameColumns, type Column } from './tableViews'
import {
  ACTION_COLUMN, CHECK_COLUMN, TOOL_COLUMNS, defaultAppearance, partitionColumns, setFrozen, setTone, tones,
  type Appearance, type Tone,
} from './columnAppearance'
import './column-settings.css'

export function columnTitle(c: Column) {
  return getLanguage() === 'en' && c.english ? c.english : systemText(c.label)
}

function toneName(tone: Tone) {
  return {
    blue: tr('蓝色', 'Blue'), teal: tr('青色', 'Teal'), gold: tr('金色', 'Gold'),
    orange: tr('橙色', 'Orange'), rose: tr('玫瑰色', 'Rose'), violet: tr('紫色', 'Violet'),
  }[tone]
}

function Palette({ value, onPick }: { value?: Tone; onPick: (tone?: Tone) => void }) {
  const clear = tr('清除高亮', 'Remove highlight')
  return (
    <div className="col-palette" role="group" aria-label={tr('整列高亮', 'Column highlight')}>
      {tones.map((tone) => (
        <button key={tone} type="button" data-tone={tone} title={toneName(tone)} aria-label={toneName(tone)}
          aria-pressed={value === tone} onClick={() => onPick(tone)}>
          <span>{value === tone && <Check size={13} strokeWidth={3} />}</span>
        </button>
      ))}
      <button type="button" title={clear} aria-label={clear} onClick={() => onPick()}>
        <span><Slash size={12} /></span>
      </button>
    </div>
  )
}

export function QuickColumnStyle({ name, appearance, onChange, close }: {
  name: string; appearance: Appearance; onChange: (value: Appearance) => void; close: () => void
}) {
  const pinned = appearance.frozen.includes(name)
  return (
    <div className="col-quick-settings">
      <button type="button" className="col-quick-pin" onClick={() => {
        onChange(setFrozen(appearance, [name], !pinned))
        close()
      }}>
        {pinned ? <PinOff size={15} /> : <Pin size={15} />}
        {pinned ? tr('取消冻结此列', 'Unfreeze column') : tr('冻结此列', 'Freeze column')}
      </button>
      <div className="col-quick-tone">
        <span>{tr('整列高亮', 'Highlight')}</span>
        <Palette value={appearance.highlights[name]} onPick={(tone) => onChange(setTone(appearance, [name], tone))} />
      </div>
    </div>
  )
}

type Props = {
  columns: Column[]
  visible: string[]
  hiddenTools: string[]
  essentials: string[]
  appearance: Appearance
  selectable: boolean
  actionRail: boolean
  busy: boolean
  onClose: () => void
  onApply: (changes: { next: Appearance; keys: string[]; hiddenTools: string[]; resetView: boolean; dimensions: boolean }) => void
}
type Group = 'all' | 'visible' | 'hidden' | 'frozen' | 'highlighted'

export function ColumnSettings({
  columns, visible, hiddenTools, essentials, appearance, selectable, actionRail, busy, onClose, onApply,
}: Props) {
  const [draft, setDraft] = useState(appearance)
  const [shown, setShown] = useState(() => [...visible, ...TOOL_COLUMNS.filter((key) => !hiddenTools.includes(key))])
  const [selection, setSelection] = useState<string[]>([])
  const [query, setQuery] = useState('')
  const [group, setGroup] = useState<Group>('all')
  const [expanded, setExpanded] = useState('')
  const [dimensions, setDimensions] = useState(false)
  const [useEssentials, setUseEssentials] = useState(false)
  const dataKeys = shown.filter((key) => !TOOL_COLUMNS.includes(key))
  const hidden = TOOL_COLUMNS.filter((key) => !shown.includes(key))
  const resetView = useEssentials && !hidden.length && sameColumns(dataKeys, essentials)
  const list = useRef<HTMLDivElement>(null)
  // Keep rows in their initial positions when toggling several columns.
  const [keys] = useState(() => [
    ...(selectable ? [CHECK_COLUMN] : []),
    ...partitionColumns(visible, appearance.frozen).ordered,
    ...columns.map((c) => c.key).filter((key) => !visible.includes(key)), ACTION_COLUMN,
  ])
  const labels = new Map(columns.map((c) => [c.key, columnTitle(c)]))
  labels.set(CHECK_COLUMN, tr('行选择框', 'Row selection'))
  labels.set(ACTION_COLUMN, systemText('操作'))
  const isVisible = (key: string) => shown.includes(key)
  const isFrozen = (key: string) => key === ACTION_COLUMN ? (draft.actions ?? actionRail) : draft.frozen.includes(key)
  const groups = [
    { key: 'all', label: tr('全部', 'All'), test: () => true },
    { key: 'visible', label: tr('已显示', 'Visible'), test: isVisible },
    { key: 'hidden', label: tr('已隐藏', 'Hidden'), test: (key: string) => !isVisible(key) },
    { key: 'frozen', label: tr('已冻结', 'Frozen'), test: isFrozen },
    { key: 'highlighted', label: tr('已高亮', 'Highlighted'), test: (key: string) => !!draft.highlights[key] },
  ] as const
  const active = groups.find((item) => item.key === group)!
  const needle = query.trim().toLowerCase()
  const matches = keys.filter((key) => active.test(key) && (labels.get(key) + ' ' + key).toLowerCase().includes(needle))
  const allSelected = !!matches.length && matches.every((key) => selection.includes(key))
  function toggleSelection(target: string[], checked: boolean) {
    setSelection(checked ? [...new Set([...selection, ...target])] : selection.filter((key) => !target.includes(key)))
    setExpanded('')
  }
  function show(target: string[]) {
    setShown((previous) => [...new Set([...previous, ...target])])
  }
  function hide(target: string[]) {
    setShown((previous) => previous.filter((key) => !target.includes(key)))
    setExpanded('')
  }
  function freeze(target: string[], enabled: boolean) {
    if (enabled) show(target)
    setDraft(setFrozen(draft, target, enabled))
    setExpanded('')
  }
  function highlight(target: string[], tone?: Tone) {
    if (tone) show(target)
    setDraft(setTone(draft, target, tone))
    setExpanded('')
  }
  function resetSearch() {
    list.current?.scrollTo(0, 0)
    setExpanded('')
  }
  const firstTone = draft.highlights[selection[0]]
  const commonTone = selection.every((key) => draft.highlights[key] === firstTone) ? firstTone : undefined
  const selectAll = tr('选择当前列表中的列', 'Select listed columns')
  const selected = tr('已选 ' + selection.length + ' 列', selection.length + ' selected')
  return (
    <Modal title={tr('列设置', 'Column settings')} wide onClose={onClose}>
      <div className="column-studio">
        <div className="col-browser">
          <div className="col-search">
            <Search size={15} />
            <input type="search" value={query} placeholder={tr('搜索列名', 'Find a column')}
              aria-label={tr('搜索列名', 'Find a column')} onChange={(e) => { setQuery(e.target.value); resetSearch() }} />
          </div>
          <div className="col-groups" role="group" aria-label={tr('筛选列', 'Filter columns')}>
            {groups.map((item) => (
              <button type="button" key={item.key} aria-pressed={item.key === group}
                onClick={() => { setGroup(item.key); resetSearch() }}>
                {item.label}<span>{keys.filter(item.test).length}</span>
              </button>
            ))}
          </div>
        </div>
        <div className={'col-strip' + (selection.length ? ' has-columns' : '')}>
          <label>
            <input type="checkbox" aria-label={selectAll} disabled={!matches.length} checked={allSelected}
              ref={(el) => { if (el) el.indeterminate = !allSelected && matches.some((key) => selection.includes(key)) }}
              onChange={(e) => toggleSelection(matches, e.target.checked)} />
            {selection.length ? selected : tr('列名', 'Column')}
          </label>
          {selection.length ? (
            <>
              <button type="button" onClick={() => show(selection)}><Eye size={14} />{tr('显示', 'Show')}</button>
              <button type="button" onClick={() => hide(selection)}><EyeOff size={14} />{tr('隐藏', 'Hide')}</button>
              <button type="button" onClick={() => freeze(selection, true)}><Pin size={14} />{tr('冻结', 'Freeze')}</button>
              <button type="button" onClick={() => freeze(selection, false)}>{tr('解冻', 'Unfreeze')}</button>
              <Palette value={commonTone} onPick={(tone) => highlight(selection, tone)} />
              <button type="button" aria-label={tr('清除选择', 'Clear selection')} onClick={() => setSelection([])}><X size={15} /></button>
            </>
          ) : (
            <>
              <span>{tr('显示', 'Show')}</span>
              <span>{tr('冻结', 'Freeze')}</span>
              <span>{tr('整列高亮', 'Highlight')}</span>
            </>
          )}
        </div>
        <div className="col-list" ref={list}>
          {!matches.length && <p className="col-none">{tr('没有匹配的列', 'No matching columns')}</p>}
          {matches.map((key) => {
            const label = labels.get(key) || key
            const visibleNow = isVisible(key)
            const pinned = isFrozen(key)
            const tone = draft.highlights[key]
            const pinLabel = (pinned ? tr('取消冻结', 'Unfreeze') : tr('冻结', 'Freeze')) + ' · ' + label
            const toggleLabel = (visibleNow ? tr('隐藏', 'Hide') : tr('显示', 'Show')) + ' · ' + label
            return (
              <div className="col-entry" key={key} data-selected={selection.includes(key) || undefined}>
                <div className="col-item">
                  <label>
                    <input type="checkbox" checked={selection.includes(key)} aria-label={tr('选择列 · ', 'Select column · ') + label}
                      onChange={(e) => toggleSelection([key], e.target.checked)} />
                    <span data-muted={!visibleNow || undefined}>{label}</span>
                  </label>
                  <button className="col-eye" type="button" title={toggleLabel} aria-label={toggleLabel}
                    aria-pressed={visibleNow} onClick={() => visibleNow ? hide([key]) : show([key])}>
                    {visibleNow ? <Eye size={16} /> : <EyeOff size={16} />}
                  </button>
                  <button className="col-pin" type="button" title={pinLabel} aria-label={pinLabel}
                    aria-pressed={pinned} onClick={() => freeze([key], !pinned)}>
                    <Pin size={15} fill={pinned ? 'currentColor' : 'none'} />
                  </button>
                  <button className="col-current" type="button" aria-expanded={expanded === key}
                    aria-label={tr('高亮 · ', 'Highlight · ') + label}
                    onClick={() => setExpanded(expanded === key ? '' : key)}>
                    <i data-tone={tone} />{tone ? toneName(tone) : tr('无', 'None')}<ChevronDown size={13} />
                  </button>
                </div>
                {expanded === key && (
                  <div className="col-tone-editor" ref={(el) => { el?.scrollIntoView({ block: 'nearest' }) }}>
                    <Palette value={tone} onPick={(color) => highlight([key], color)} />
                  </div>
                )}
              </div>
            )
          })}
        </div>
        <div className="col-commands">
          <span>{tr('勾选列名可批量设置，冻结或高亮会同时显示该列。', 'Select names to edit together. Freezing or highlighting also shows the column.')}</span>
          <button type="button" onClick={() => setDraft({ frozen: [], highlights: draft.highlights, actions: false })}>
            {tr('全部解冻', 'Unfreeze all')}
          </button>
          <button type="button" onClick={() => setDraft({ ...draft, highlights: {} })}>
            {tr('清除全部高亮', 'Clear highlights')}
          </button>
        </div>
        <div className="col-footer">
          <details onBlur={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false
          }}>
            <summary><RotateCcw size={14} />{tr('恢复默认', 'Reset')}<ChevronDown size={13} /></summary>
            <div>
              <button type="button" onClick={(e) => { setDraft(defaultAppearance()); e.currentTarget.closest('details')!.open = false }}>
                {tr('恢复默认冻结和配色', 'Reset pins and colours')}
              </button>
              <button type="button" onClick={(e) => { setDimensions(true); e.currentTarget.closest('details')!.open = false }}>
                {tr('恢复默认表头尺寸', 'Reset header dimensions')}
              </button>
              <button type="button" onClick={(e) => {
                setUseEssentials(true)
                setShown([...essentials, ...TOOL_COLUMNS])
                setSelection([])
                setQuery('')
                setGroup('visible')
                resetSearch()
                e.currentTarget.closest('details')!.open = false
              }}>
                {tr('恢复简洁视图', 'Reset to essentials')}
              </button>
            </div>
          </details>
          {resetView && <small>{tr('应用后恢复简洁视图', 'Reset view on apply')}</small>}
          {dimensions && <small>{tr('应用后恢复表头尺寸', 'Reset sizes on apply')}</small>}
          <button type="button" className="secondary" onClick={onClose}>{tr('取消', 'Cancel')}</button>
          <button type="button" className="primary" onClick={() => onApply({ next: draft, keys: dataKeys, hiddenTools: hidden, resetView, dimensions })}
            disabled={busy}>{tr('应用', 'Apply')}</button>
        </div>
      </div>
    </Modal>
  )
}
