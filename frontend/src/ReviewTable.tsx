import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Check,
  ChevronDown,
  Columns3,
  ExternalLink,
  Filter,
  RotateCcw,
  SlidersHorizontal,
} from 'lucide-react'
import type { CSSProperties, ReactNode } from 'react'
import { memo, useMemo, useImperativeHandle, useLayoutEffect, useRef, useState, type Ref, type RefObject } from 'react'
import { fmt } from './api'
import { useDelayedLoading } from './BrandLoading'
import ColumnFilterMenu, { describeFilter } from './ColumnFilterMenu'
import { getLanguage, systemText, tr } from './i18n'
import {
  draftOrderTotal,
  editableQuantityField,
  type Column,
  type Density,
  type ViewPreset,
} from './plan/tableViews'
import { ToolMenu } from './plan/ToolMenu'
import MaterialPreview from './plan/MaterialPreview'
import { columnTitle, QuickColumnStyle } from './plan/ColumnSettings'
import {
  ACTION_COLUMN, CHECK_COLUMN, freezeLayout, moveColumn, partitionColumns, type Appearance, type Tone,
} from './plan/columnAppearance'
import { planMessage, tableDisplay } from './planMessages'
import { revealTableCell, useQuantityNavigation } from './quantityNavigation'
import './review-table-layout.css'
import { HeaderHeightHandle, ResizeHandle, useReviewWidths } from './ReviewColumns'
import { materialMarks, PlanQuantity } from './ReviewMaterial'
import { Badge } from './ui'
import WindowedRows from './WindowedRows'

type ViewControlsProps = {
  expanded: boolean
  children: ReactNode
  hasCustom: boolean
  preset: ViewPreset
  onChange: (preset: ViewPreset) => void
  density: Density
  onDensityChange: (density: Density) => void
  disabled?: boolean
}

export function TableViewControls({
  expanded,
  preset,
  onChange,
  density,
  onDensityChange,
  disabled,
  children,
  hasCustom,
}: ViewControlsProps) {
  if (expanded) {
    const presets = [
      { key: 'quick', label: systemText('快速审核') },
      { key: 'inventory', label: systemText('库存依据') },
      { key: 'all', label: systemText('完整数据') },
    ]
    return (
      <>
        <div className="table-view-controls">
          <select
            aria-label={systemText('表格视图')}
            value={preset}
            disabled={disabled}
            onChange={(e) => onChange(e.target.value as ViewPreset)}
          >
            {presets.map((p) => (
              <option key={p.key} value={p.key}>
                {p.label}
              </option>
            ))}
            {hasCustom && <option value="custom">{systemText('自定义视图')}</option>}
          </select>
          <select
            aria-label={systemText('表格密度')}
            value={density}
            disabled={disabled}
            onChange={(e) => onDensityChange(e.target.value as Density)}
          >
            <option value="compact">{systemText('紧凑行距')}</option>
            <option value="standard">{systemText('标准行距')}</option>
          </select>
        </div>
        {children}
      </>
    )
  }
  const presets: Record<ViewPreset, string> = {
    quick: tr('简洁视图', 'Essentials'),
    inventory: systemText('库存依据'),
    all: systemText('完整数据'),
    custom: systemText('自定义视图'),
  }
  return (
    <ToolMenu
      kind="view"
      label={systemText('表格视图')}
      disabled={disabled}
      trigger={
        <>
          <Columns3 size={16} />
          <span>{presets[preset]}</span>
          <ChevronDown size={13} />
        </>
      }
    >
      {(close) => (
        <>
          <div className="view-presets">
            {(Object.keys(presets) as ViewPreset[])
              .filter((key) => key !== 'custom' || hasCustom)
              .map((key) => (
                <button
                  key={key}
                  type="button"
                  aria-pressed={key === preset}
                  disabled={disabled}
                  onClick={() => {
                    onChange(key)
                    close()
                  }}
                >
                  {presets[key]}
                  {key === preset && <Check size={16} />}
                </button>
              ))}
          </div>
          <div className="view-density" role="group" aria-label={systemText('表格密度')}>
            {(['standard', 'compact'] as const).map((key) => (
              <button
                key={key}
                type="button"
                aria-pressed={key === density}
                disabled={disabled}
                onClick={() => onDensityChange(key)}
              >
                {systemText(key === 'standard' ? '标准行距' : '紧凑行距')}
              </button>
            ))}
          </div>
          {children}
        </>
      )}
    </ToolMenu>
  )
}

export type TableState = { filters: Record<string, any>; sortKey: string; sortDirection: string }
export const EMPTY_TABLE: TableState = { filters: {}, sortKey: '', sortDirection: 'asc' }
export function ColumnPicker({ disabled, onOpen }: { disabled: boolean; onOpen: () => void }) {
  return (
    <button type="button" className="column-settings plan-tool-trigger tool-view" disabled={disabled}
      aria-haspopup="dialog" title={tr('显示列、冻结与整列高亮', 'Visibility, freezing and column highlights')}
      onClick={onOpen}>
      <SlidersHorizontal size={15} />{tr('列设置', 'Column settings')}
    </button>
  )
}

type DisplayColumn = Column & {
  cell: {
    'data-tone'?: Tone
    'data-frozen'?: 'left' | 'edge'
    style?: CSSProperties
  }
}

function columnClass(c: Column) {
  return c.key === 'material_code'
    ? 'material-code-col'
    : c.key === 'material_name'
      ? 'material-col'
      : ['sea_plan_qty', 'adjusted_plan'].includes(c.key)
        ? 'numeric-col sea-col'
        : ['air_plan_qty', 'adjusted_air'].includes(c.key)
          ? 'numeric-col air-col'
          : c.type === 'number'
            ? 'numeric-col'
            : undefined
}

type RowActions = {
  setNumber: (id: string, key: string, value: string) => void
  onDetail: (row: any, trigger: HTMLElement) => void
}

type MaterialCellProps = {
  row: any
  columns: DisplayColumn[]
  edit?: Record<string, string>
  editable: boolean
  locked: boolean
  busy: boolean
  actions: RefObject<RowActions>
}

function renderMaterialTags(marks: ReturnType<typeof materialMarks>) {
  if (!marks.special.length && !marks.size) return null
  const size = marks.size && tableDisplay('size', marks.size)
  return (
    <>
      {marks.special.map((mark) => (
        <em
          key={mark.key}
          className="material-mark special"
          title={mark.label + ' · ' + mark.basis}
          aria-label={mark.label + ' · ' + mark.basis}
        >
          {mark.label}
        </em>
      ))}
      {size && (
        <em className={'material-mark ' + (marks.highlighted ? 'large' : 'neutral')} title={size}>
          {size}
        </em>
      )}
    </>
  )
}

// Selection and quick decisions live on the two sides of the row. They
// shouldn't rebuild the material cells between them on every click.
const MaterialCells = memo(function MaterialCells({
  row, columns, edit, editable, locked, busy, actions, marks,
}: MaterialCellProps & {
  marks: ReturnType<typeof materialMarks>
}) {
  // Keep formatted values stable when an editor, selection or dialog changes.
  // Only the interactive cells need live draft values, lock state and callbacks.
  // The column catalog changes on language switch as well as preset changes.
  const returned = !!row.quantity_revision?.history?.length
  const tags = useMemo(() => renderMaterialTags(marks), [marks])
  const draftTotal = editable && edit && row.table_values && 'order_total' in row.table_values
    ? returned && Object.values(edit).some(value => value === '') ? null
      : draftOrderTotal(row.input, returned ? {} : row.table_values, edit)
    : undefined
  const values = useMemo(
    () =>
      columns.map((c) =>
        c.key === 'material_name' || (editable && editableQuantityField(c.key, returned)) ? null : (
          <td key={c.key} className={columnClass(c)} {...c.cell}>
            {displayValue(row, c, draftTotal)}
            {c.key === 'material_type' && tags && <small className="material-meta">{tags}</small>}
          </td>
        ),
      ),
    [row, columns, editable, draftTotal, returned, tags],
  )
  function control(col: Column) {
    const i = row.input,
      d = row.decision
    if (col.key === 'material_name')
      return (
        <>
          <button
            className="material-link"
            aria-description={tr('悬停查看近期满足率，点击查看物料详情', 'Hover for fill rates. Click for material details.')}
            disabled={locked}
            onClick={(e) => actions.current.onDetail(row, e.currentTarget)}
          >
            {i.material_name || '—'}
          </button>
          <small className="material-meta">
            <span>{i.material_abc || systemText('未分类')}</span>
            {tags}
            {editable && row.return_requested && (
              <em className="exception-tag">{systemText('上版需修改')}</em>
            )}
            {row.submission_override && row.submission_override.mode !== 'advisory' && (
              <em className="exception-tag">{systemText('带问题提交')}</em>
            )}
            {d?.forced && <em className="exception-tag">{systemText('例外终审')}</em>}
          </small>
        </>
      )
    const field = editableQuantityField(col.key, returned)!
    return (
      <PlanQuantity
        value={edit?.[field] ?? (returned ? row.table_values[col.key] : i[field]) ?? ''}
        fallback={returned ? i[field] : undefined}
        hint={returned ? revisionHint(row, col.key) : undefined}
        step={i.quantity_step || 1}
        label={i.material_code + ' ' + col.label}
        disabled={busy}
        edited={edit?.[field] !== undefined}
        onChange={(value) => actions.current.setNumber(row.id, field, value)}
      />
    )
  }
  return columns.map((c, index) =>
    values[index] ?? (
      <td key={c.key} className={columnClass(c)} {...c.cell}>
        {control(c)}
      </td>
    ),
  )
})

function MaterialRow({
  selected, selection, rowDetails, children, ...cells
}: MaterialCellProps & {
  selected: boolean
  selection: ReactNode
  rowDetails: boolean
  children: ReactNode
}) {
  const { row, columns, locked, actions } = cells
  const marks = useMemo(() => materialMarks(row), [row, columns])
  return (
    <tr
      data-material-row={row.id}
      tabIndex={rowDetails && !locked ? 0 : undefined}
      title={rowDetails ? tr('双击或按 Enter 查看物料详情', 'Double-click or press Enter for details') : undefined}
      onDoubleClick={rowDetails && !locked ? (e) => {
        if (!(e.target as Element).closest('button,input,select,textarea,a')) actions.current.onDetail(row, e.currentTarget)
      } : undefined}
      onKeyDown={rowDetails && !locked ? (e) => {
        if (e.key === 'Enter' && e.target === e.currentTarget) actions.current.onDetail(row, e.currentTarget)
      } : undefined}
      className={[
        selected && 'selected',
        marks.special.length > 0 && 'special-row',
        marks.highlighted && 'large-row',
      ]
        .filter(Boolean)
        .join(' ')}
    >
      {selection}
      <MaterialCells {...cells} marks={marks} />
      {children}
    </tr>
  )
}

function revisionHint(row: any, key: string) {
  const pos = key === 'adjusted_plan' ? 1 : 2
  const history: string[][] = row.quantity_revision.history
  const current = row.input[pos === 1 ? 'sea_plan_qty' : 'air_plan_qty']
  return [...history.map(entry => 'V' + entry[0] + '  ' + fmt(entry[pos])),
    tr('本版', 'Current') + '  ' + fmt(current)].join('\n')
}

function displayValue(row: any, col: Column, draftTotal?: number | null) {
  const i = row.input,
    v = row.table_values?.[col.key],
    d = row.decision
  if (col.key === 'adjusted_decision' && v && draftTotal !== undefined && draftTotal !== Number(row.table_values.order_total))
    return <span className="muted">{tr('保存后重算', 'Recalculates on save')}</span>
  if (col.key === 'sales_trend') {
    const up = v?.startsWith('增加')
    const down = v?.startsWith('减少')
    const label = tableDisplay(col.key, v)
    return <span className={up || down ? 'review-trend' : 'muted'}
      title={label + ' · ' + tr('近三个月月均销量与近半年月均销量对比', '3-month vs 6-month average sales')}>
      {up ? <ArrowUp size={13} aria-hidden /> : down ? <ArrowDown size={13} aria-hidden /> : null}
      {label || '—'}
    </span>
  }
  if (col.key === 'air_allowed') {
    const label = tableDisplay(col.key, v)
    const restricted = v === '否'
    const hint = restricted ? tr('不可运输方式包含 AIR，请核对空运计划', 'AIR is excluded. Check the air quantity.')
      : v === '无数据' ? tr('缺少运输限制数据，请核实', 'Transport restrictions unavailable. Please verify.') : label
    return <span className={restricted ? 'text-coral' : v === '是' ? '' : 'muted'} title={hint}>{label || '—'}</span>
  }
  if (col.key === 'material_code')
    return (
      <span className="material-code-value" title="">
        {i.material_code}
      </span>
    )
  if (
    ['on_hand_months', 'pipeline_days', 'future_days'].includes(col.key) &&
    row.result.m === '0' &&
    'advice' in row.result
  )
    return <span className="muted">{systemText('无销量')}</span>
  if (col.key === 'status') {
    const r = row.result
    return (
      <>
        <Badge
          value={
            ['ERROR', 'PENDING'].includes(r.data_status)
              ? r.data_status
              : r.review_mode === 'AUTO'
                ? r.quantity_status
                : r.review_mode
          }
        />
        {r.turnover_warning && <small className="text-coral">{planMessage(r.turnover_warning)}</small>}
        {r.delay_replenishment && <small className="text-coral">{systemText('建议延迟补货')}</small>}
      </>
    )
  }
  if (col.key === 'review_note' && row.return_feedback) {
    const feedback = row.return_feedback
    const source = [tr('历史', 'Prior') + ' V' + feedback.seq, feedback.reviewer_name].filter(Boolean).join(' · ')
    const text = feedback.reason || feedback.reason_code || ''
    const separate = d || (row.return_reason && row.return_reason !== text)
    return (
      <span className="feedback-cell" title={[separate && v, source, text].filter(Boolean).join('\n')}>
        {separate && <span>{v || '—'}</span>}
        <small className="feedback-origin">{source}</small>
        {!separate && <span>{v}</span>}
      </span>
    )
  }
  if (col.key === 'decision') {
    const reason = d ? d.reason : row.return_requested ? row.return_reason : ''
    return (
      <>
        {d ? (
          <Badge value={d.status} label={systemText(v)} />
        ) : v === '需修改' ? (
          <Badge value="RETURNED" label={systemText(v)} />
        ) : (
          <span className="muted">{systemText(v)}</span>
        )}
        {reason && (
          <small className="decision-reason" title={reason}>
            {reason}
          </small>
        )}
      </>
    )
  }
  if (col.type === 'number' || col.key === 'replacement_rate') {
    if (row.quantity_revision?.history?.length && ['adjusted_plan','adjusted_air'].includes(col.key)) {
      const sea = col.key === 'adjusted_plan'
      const previous = row.quantity_revision.history.at(-1)[sea ? 1 : 2]
      const current = row.input[sea ? 'sea_plan_qty' : 'air_plan_qty']
      const changed = Number(previous) !== Number(current)
      return <span className="mono review-number quantity-change" title={revisionHint(row, col.key)}>
        {changed && <small><s>{fmt(previous)}</s> → </small>}
        {fmt(v)}
      </span>
    }
    const value = col.key === 'replacement_rate' && v != null ? fmt(Number(v) * 100) + '%' : fmt(v)
    return (
      <span className="mono review-number" title={value}>
        {value}
      </span>
    )
  }
  const display = tableDisplay(col.key, v)
  return (
    <span
      className={['reason', 'air_reason', 'attention'].includes(col.key) ? 'clipped-cell' : ''}
      title={display}
    >
      {display || '—'}
    </span>
  )
}

export default function ReviewTable({
  ver,
  loadState,
  openingDetail,
  loadRows,
  rangeKey,
  visible: baseKeys,
  showSelection,
  showActions,
  resetDimensionsRef,
  layoutOwner,
  layoutPreset,
  appearance,
  onAppearance,
  onColumnSettings,
  filterContext,
  onReorder,
  quickActions,
  state,
  onState,
  editable,
  reviewing,
  dirty,
  busy = false,
  selected,
  setSelected,
  edits,
  setNumber,
  onDetail,
}: RowActions & {
  ver: any
  rangeKey: string
  loadRows: (ids: string[], signal: AbortSignal) => Promise<void>
  loadState: 'ready' | 'pending' | 'failed'
  openingDetail: boolean
  visible: string[]
  showSelection: boolean
  showActions: boolean
  resetDimensionsRef: Ref<() => void>
  layoutOwner: string
  layoutPreset: ViewPreset
  appearance: Appearance
  onAppearance: (value: Appearance) => void
  onColumnSettings: () => void
  filterContext: string
  onReorder: (keys: string[]) => void
  quickActions?: (row: any) => ReactNode
  state: TableState
  onState: (s: TableState) => void
  editable: boolean
  reviewing: boolean
  dirty: boolean
  busy?: boolean
  selected: Set<string>
  setSelected: (fn: (s: Set<string>) => Set<string>) => void
  edits: any
}) {
  const actions = useRef({ onDetail, setNumber })
  useLayoutEffect(() => {
    actions.current = { onDetail, setNumber }
  }, [onDetail, setNumber])
  const [filterCol, setFilterCol] = useState<(Column & { anchor: HTMLButtonElement }) | null>(null)
  const dragging = useRef('')
  const pointedHeader = useRef<HTMLTableCellElement | null>(null)
  function pointToHeader(header: HTMLTableCellElement | null) {
    if (pointedHeader.current === header) return
    pointedHeader.current?.removeAttribute('data-body-hover')
    header?.setAttribute('data-body-hover', '')
    pointedHeader.current = header
  }
  const [source, setSource] = useState('')
  const [drop, setDrop] = useState<{ key: string; edge: 'before' | 'after' } | null>(null)
  const [announcement, setAnnouncement] = useState('')
  const staleRows = loadState !== 'ready'
  const scroll = useRef<HTMLDivElement>(null)
  useQuantityNavigation(scroll, editable, dirty)
  useLayoutEffect(() => {
    if (scroll.current) scroll.current.scrollTop = 0
  }, [rangeKey])
  const pending = loadState === 'pending' || openingDetail
  const showProgress = useDelayedLoading(pending)
  const language = getLanguage()
  const catalog: Column[] = useMemo(
    () => (ver.columns || []).map((c: Column) => ({ ...c, label: columnTitle(c) })),
    [ver.columns, language],
  )
  const { ordered, requested } = useMemo(
    () => partitionColumns(baseKeys, appearance.frozen), [baseKeys, appearance.frozen],
  )
  const orderedColumns = useMemo(
    () => ordered.map((key) => catalog.find((c) => c.key === key)).filter((c): c is Column => !!c),
    [ordered, catalog],
  )
  const checkWidth = showSelection ? 38 : 0
  const actionWidth = !showActions ? 0 : reviewing && quickActions ? 108 : 48
  const rowDetails = !showActions && !baseKeys.includes('material_name')
  const layout = useReviewWidths(layoutOwner, layoutPreset, baseKeys.join(','), orderedColumns, checkWidth, actionWidth, editable)
  const { checkPinned, actionPinned, count: frozenCount, suspended } = freezeLayout(
    ordered, requested, layout.widths, checkWidth, actionWidth, layout.available, appearance,
  )
  const checkPin = checkPinned ? (frozenCount ? 'left' : 'edge') : undefined
  const columns = useMemo<DisplayColumn[]>(() => {
    // Offsets use the live CSS track variables, including intermediate pointer-resize frames.
    let offset = checkPinned ? 'var(--check-width)' : '0px'
    return orderedColumns.map((c, index) => {
      const cell: DisplayColumn['cell'] = { 'data-tone': appearance.highlights[c.key] }
      if (index < frozenCount) {
        cell['data-frozen'] = index === frozenCount - 1 ? 'edge' : 'left'
        cell.style = { left: 'calc(' + offset + ')' }
        offset += ' + var(--width-' + c.key + ')'
      }
      return { ...c, cell }
    })
  }, [orderedColumns, appearance.highlights, frozenCount, checkPinned])
  useImperativeHandle(resetDimensionsRef, () => layout.resetDimensions)
  const locked = dirty || busy
  function nextOrder(from: string, to: string, edge: 'before' | 'after') {
    return locked ? null : moveColumn(baseKeys, appearance.frozen, from, to, edge)
  }
  function finishDrag() {
    dragging.current = ''
    setSource('')
    setDrop(null)
  }
  function reorder(from: string, to: string, edge: 'before' | 'after') {
    const next = nextOrder(from, to, edge)
    if (next) {
      onReorder(next)
      const label = catalog.find((c) => c.key === from)?.label || from,
        position = partitionColumns(next, appearance.frozen).ordered.indexOf(from) + 1
      setAnnouncement(tr(`${label}已移至第 ${position} 列`, `${label} moved to column ${position}`))
    }
  }
  function edgeAt(th: HTMLTableCellElement, x: number): 'before' | 'after' {
    const rect = th.getBoundingClientRect()
    return x < rect.left + rect.width / 2 ? 'before' : 'after'
  }
  const pageIds: string[] = ver.page_ids ?? ver.items.map((row: any) => row.id)
  const pageSelected = pageIds.length > 0 && pageIds.every((id) => selected.has(id))
  const pageMixed = !pageSelected && pageIds.some((id) => selected.has(id))
  function selectPage(checked: boolean) {
    setSelected((current) => {
      const next = new Set(current)
      for (const id of pageIds) {
        if (checked) next.add(id)
        else next.delete(id)
      }
      return next
    })
  }
  function sort(key: string) {
    onState({
      ...state,
      sortKey: state.sortKey === key && state.sortDirection === 'desc' ? '' : key,
      sortDirection: state.sortKey === key && state.sortDirection === 'asc' ? 'desc' : 'asc',
    })
  }
  function openHeader(column: Column, th: HTMLTableCellElement) {
    const anchor = [...th.querySelectorAll<HTMLButtonElement>('.column-sort,.column-compact-menu')]
      .find((button) => button.getClientRects().length > 0)
    if (anchor && !locked) setFilterCol({ ...column, anchor })
  }
  function toggleColumnMenu(column: Column, anchor: HTMLButtonElement) {
    setFilterCol((current) => (current?.key === column.key ? null : { ...column, anchor }))
  }
  const count = Object.keys(state.filters).length
  return (
    <>
      {(count > 0 || state.sortKey) && (
        <div className="table-query-state">
          <span>
            {count > 0 ? tr(`${count} 列筛选 · `, `${count} active column filters · `) : ''}
            {ver.total} / {ver.summary.total} {systemText('行')}
            {state.sortKey
              ? ' · ' +
                (catalog.find((c) => c.key === state.sortKey)?.label || '') +
                ' ' +
                (state.sortDirection === 'asc' ? systemText('升序') : systemText('降序'))
              : ''}
          </span>
          {Object.entries(state.filters).map(([key, rule]) => {
            const label =
              (catalog.find((c) => c.key === key)?.label || key) + ' · ' + describeFilter(key, rule)
            return (
              <button
                key={key}
                type="button"
                className="filter-chip"
                disabled={locked}
                title={label + ' · ' + systemText('清除此列筛选')}
                onClick={() => {
                  const filters = { ...state.filters }
                  delete filters[key]
                  onState({ ...state, filters })
                }}
              >
                {label} ×
              </button>
            )
          })}
          <button disabled={locked} className="text-button" onClick={() => onState(EMPTY_TABLE)}>
            {systemText('清除筛选与排序')}
          </button>
        </div>
      )}
      {showProgress && (
        <div className="plan-query-strip" role="status">
          <span className="brand-wait-track" aria-hidden="true" />
          <span className="review-sr-only">
            {openingDetail
              ? tr('正在读取物料详情…', 'Loading material details…')
              : tr('正在更新明细…', 'Updating line items…')}
          </span>
        </div>
      )}
      {layout.available > 0 && suspended > 0 && (
        <button type="button" className="col-width-note" onClick={onColumnSettings} disabled={busy}>
          {tr('宽度不足，' + suspended + ' 列暂随表格滚动 · 调整冻结列',
            'Not enough space. ' + suspended + ' columns scroll temporarily · Adjust frozen columns')}
        </button>
      )}
      <div ref={scroll} className="table-scroll plan-scroll" aria-busy={pending}>
        <span className="review-sr-only" role="status">
          {announcement}
        </span>
        <table
          className="plan-table expanded-table layout-table"
          data-preset={layoutPreset}
          data-editable={editable || undefined}
          ref={layout.tableRef}
          style={layout.style}
          data-reordering={!!source}
          data-review-actions={Boolean(showActions && reviewing && quickActions)}
          data-pin-actions={actionPinned}
          aria-label={systemText('计划物料')}
          onPointerOver={(e) => {
            const cell =
              e.pointerType !== 'touch' && e.target instanceof Element ? e.target.closest('td') : null
            const header =
              cell && cell.colSpan === 1 && cell.closest('table') === e.currentTarget
                ? e.currentTarget.tHead?.rows[0]?.cells[cell.cellIndex]
                : null
            pointToHeader(header?.hasAttribute('data-col') ? header : null)
          }}
          onPointerLeave={() => pointToHeader(null)}
          onPointerCancel={() => pointToHeader(null)}
        >
          <colgroup>
            {checkWidth > 0 && <col style={{ width: checkWidth }} />}
            {columns.map((c) => (
              <col key={c.key} style={{ width: 'var(--width-' + c.key + ')' }} />
            ))}
            {showActions && <col />}
          </colgroup>
          <thead
            onFocusCapture={(e) => {
              pointToHeader(null)
              revealTableCell(e.target)
            }}
          >
            <tr>
              {showSelection && (
                <th className="check-cell" data-frozen={checkPin} data-tone={appearance.highlights[CHECK_COLUMN]}>
                  <input
                    type="checkbox"
                    aria-label={systemText('选择当前页')}
                    disabled={busy || staleRows || !ver.items.length}
                    checked={pageSelected}
                    ref={(el) => {
                      if (el) el.indeterminate = pageMixed
                    }}
                    onChange={(e) => selectPage(e.target.checked)}
                  />
                </th>
              )}
              {columns.map((c, index) => {
                const movable = !locked
                const shortLabel =
                  layoutPreset === 'quick' && c.key === 'decision' ? tr('复审决定', 'Decision') : c.label
                const dragHint = movable ? tr('拖动换序', 'Drag to reorder') : ''
                return (
                  <th
                    key={c.key}
                    scope="col"
                    data-col={c.key}
                    {...c.cell}
                    onContextMenu={(e) => {
                      if (locked) return
                      e.preventDefault()
                      openHeader(c, e.currentTarget)
                    }}
                    data-movable={movable || undefined}
                    className={columnClass(c)}
                    aria-sort={
                      state.sortKey === c.key
                        ? state.sortDirection === 'asc'
                          ? 'ascending'
                          : 'descending'
                        : 'none'
                    }
                    data-drag-source={source === c.key || undefined}
                    data-drop-edge={drop?.key === c.key ? drop.edge : undefined}
                    onDragStart={(e) => {
                      if (
                        !movable ||
                        !(e.target instanceof Element) ||
                        !e.target.closest('[draggable="true"]')
                      ) {
                        e.preventDefault()
                        return
                      }
                      pointToHeader(null)
                      dragging.current = c.key
                      setSource(c.key)
                      setFilterCol(null)
                      e.dataTransfer.effectAllowed = 'move'
                      e.dataTransfer.setData('text/plain', c.key)
                      const rect = e.currentTarget.getBoundingClientRect()
                      e.dataTransfer.setDragImage(
                        e.currentTarget,
                        e.clientX - rect.left,
                        e.clientY - rect.top,
                      )
                    }}
                    onDragEnd={finishDrag}
                    onDragOver={(e) => {
                      if (!dragging.current) return
                      const edge = edgeAt(e.currentTarget, e.clientX)
                      if (!nextOrder(dragging.current, c.key, edge)) {
                        setDrop(null)
                        return
                      }
                      e.preventDefault()
                      e.dataTransfer.dropEffect = 'move'
                      setDrop((previous) =>
                        previous?.key === c.key && previous.edge === edge ? previous : { key: c.key, edge },
                      )
                    }}
                    onDragLeave={(e) => {
                      if (!(e.relatedTarget instanceof Node) || !e.currentTarget.contains(e.relatedTarget))
                        setDrop((prev) => (prev?.key === c.key ? null : prev))
                    }}
                    onDrop={(e) => {
                      if (dragging.current) {
                        e.preventDefault()
                        reorder(dragging.current, c.key, edgeAt(e.currentTarget, e.clientX))
                        finishDrag()
                      }
                    }}
                  >
                    <span
                      className="column-hover-surface"
                      aria-hidden="true"
                      draggable={movable}
                      title={movable ? dragHint : undefined}
                    />
                    <div
                      className="table-column-head"
                      onKeyDown={(e) => {
                        if (e.altKey && ['ArrowLeft', 'ArrowRight'].includes(e.key)) {
                          e.preventDefault()
                          const left = e.key === 'ArrowLeft'
                          reorder(c.key, ordered[index + (left ? -1 : 1)], left ? 'before' : 'after')
                        }
                      }}
                    >
                      <div className="column-full-head">
                        <button
                          className="column-sort"
                          disabled={locked}
                          draggable={movable}
                          aria-keyshortcuts={movable ? 'Alt+ArrowLeft Alt+ArrowRight' : undefined}
                          onClick={() => sort(c.key)}
                          title={
                            (c.key === 'override'
                              ? c.label +
                                ' · ' +
                                tr(
                                  '记录本行提交时的提醒和历史例外终审。审批结果见「审批是否同意」。',
                                  'Submission warnings and historical final overrides. See the approval decision for the outcome.',
                                )
                              : c.key === 'adjusted_decision' && ver.rule?.model === 'V4'
                                ? tr(
                                    '按调整后的海运和空运数量重算的系统建议。实际决定见「首次审批是否同意」。',
                                    'Advice for the revised sea and air quantities. See Initial review decision for the signed outcome.',
                                  )
                                : c.label + systemText(' · 切换排序')) + (movable ? ' · ' + dragHint : '')
                          }
                          aria-label={systemText('排序 ') + c.label}
                        >
                          <span>{shortLabel}</span>
                        </button>
                        <div className="column-tools">
                          <button
                            className={'sort-control' + (state.sortKey === c.key ? ' is-sorted' : '')}
                            type="button"
                            disabled={locked}
                            onClick={() => sort(c.key)}
                            aria-label={tr('切换排序 · ', 'Change sort · ') + c.label}
                            title={
                              c.label +
                              ' · ' +
                              (state.sortKey !== c.key
                                ? systemText('升序')
                                : state.sortDirection === 'asc'
                                  ? systemText('降序')
                                  : tr('清除排序', 'Clear sort'))
                            }
                          >
                            {state.sortKey !== c.key ? (
                              <ArrowUpDown size={14} />
                            ) : state.sortDirection === 'asc' ? (
                              <ArrowUp size={13} />
                            ) : (
                              <ArrowDown size={13} />
                            )}
                          </button>
                          <button
                            className={state.filters[c.key] ? 'filter-active' : ''}
                            disabled={locked}
                            data-usage-target="filter"
                            aria-haspopup="dialog"
                            aria-expanded={filterCol?.key === c.key}
                            onClick={(e) => toggleColumnMenu(c, e.currentTarget)}
                            aria-label={systemText('筛选 ') + c.label}
                            title={systemText('筛选 ') + c.label}
                          >
                            <Filter size={12} />
                          </button>
                        </div>
                      </div>
                      <button
                        type="button"
                        className="column-compact-menu"
                        disabled={locked}
                        draggable={movable}
                        aria-keyshortcuts={movable ? 'Alt+ArrowLeft Alt+ArrowRight' : undefined}
                        data-active={Boolean(state.filters[c.key]) || state.sortKey === c.key || undefined}
                        data-usage-target="filter"
                        aria-haspopup="dialog"
                        aria-expanded={filterCol?.key === c.key}
                        onClick={(e) => toggleColumnMenu(c, e.currentTarget)}
                        aria-label={tr('排序与筛选 · ', 'Sort and filter · ') + c.label}
                        title={
                          c.label +
                          ' · ' +
                          tr('排序与筛选', 'Sort and filter') +
                          (movable ? ' · ' + dragHint : '')
                        }
                      >
                        <span>{shortLabel}</span>
                      </button>
                    </div>
                    <ResizeHandle
                      column={c}
                      editable={editable}
                      width={layout.widths[c.key]}
                      preview={layout.preview}
                      resize={layout.resize}
                    />
                    <HeaderHeightHandle
                      height={layout.height}
                      keyboard={index === 0}
                      preview={layout.previewHeight}
                      save={layout.saveHeight}
                    />
                  </th>
                )
              })}
              {showActions && <th scope="col" aria-label={systemText('操作')} className="review-actions" data-tone={appearance.highlights[ACTION_COLUMN]}>
                <div className="layout-action-head">
                  {(actionWidth > 48 || !layout.customized) && systemText('操作')}
                  {layout.customized && (
                    <button
                      type="button"
                      title={systemText('恢复当前视图默认列宽')}
                      aria-label={systemText('恢复当前视图默认列宽')}
                      onClick={layout.reset}
                    >
                      <RotateCcw size={13} />
                    </button>
                  )}
                </div>
              </th>}
            </tr>
          </thead>
          <WindowedRows
            inert={staleRows}
            rows={ver.items}
            pageIds={ver.page_ids}
            loadRows={loadRows}
            columns={columns.length + Number(showSelection) + Number(showActions)}
          >
            {(r: any) => (
              <MaterialRow
                key={r.id}
                row={r}
                columns={columns}
                edit={edits[r.id]}
                selected={selected.has(r.id)}
                editable={editable}
                locked={locked}
                busy={busy}
                actions={actions}
                rowDetails={rowDetails}
                selection={
                  showSelection && (
                    <td className="check-cell" data-frozen={checkPin} data-tone={appearance.highlights[CHECK_COLUMN]}>
                      <input
                        type="checkbox"
                        aria-label={systemText('选择 ') + r.input.material_code}
                        disabled={busy}
                        checked={selected.has(r.id)}
                        onChange={(e) => {
                          const checked = e.target.checked
                          setSelected((current) => {
                            const next = new Set(current)
                            if (checked) next.add(r.id)
                            else next.delete(r.id)
                            return next
                          })
                        }}
                      />
                    </td>
                  )
                }
              >
                {showActions && <td className="review-actions" data-tone={appearance.highlights[ACTION_COLUMN]}>
                  <div>
                    {reviewing && quickActions?.(r)}
                    <button
                      className="row-detail-link"
                      disabled={locked}
                      onClick={(e) => onDetail(r, e.currentTarget)}
                      title={systemText('查看 ') + r.input.material_code}
                      aria-label={systemText('查看 ') + r.input.material_code}
                    >
                      <ExternalLink size={15} />
                    </button>
                  </div>
                </td>}
              </MaterialRow>
            )}
          </WindowedRows>
        </table>
      </div>
      {!staleRows && !locked && !openingDetail && !filterCol && (
        <MaterialPreview key={layoutOwner + '/' + rangeKey} container={scroll} version={ver.id} rows={ver.items} />
      )}
      {!ver.items.length && (
        <div className="filtered-empty">
          {ver.summary.total ? systemText('没有符合当前筛选条件的物料。') : systemText('暂无计划物料')}
        </div>
      )}
      {filterCol && (
        <ColumnFilterMenu
          key={filterCol.key}
          anchor={filterCol.anchor}
          columnStyle={
            <QuickColumnStyle name={filterCol.key} appearance={appearance} onChange={onAppearance}
              close={() => {
                filterCol.anchor.focus({ preventScroll: true })
                setFilterCol(null)
              }} />
          }
          column={catalog.find((c) => c.key === filterCol.key) || filterCol}
          rule={state.filters[filterCol.key] || {}}
          filters={state.filters}
          revision={ver.revision}
          optionsPath={'/versions/' + ver.id + '/column-options/' + filterCol.key + filterContext}
          sortDirection={state.sortKey === filterCol.key ? state.sortDirection : undefined}
          onSort={(dir) => {
            onState({ ...state, sortKey: dir ? filterCol.key : '', sortDirection: dir || 'asc' })
            setFilterCol(null)
          }}
          onClose={() => setFilterCol(null)}
          onApply={(rule) => {
            const filters = { ...state.filters }
            if (rule) filters[filterCol.key] = rule
            else delete filters[filterCol.key]
            onState({ ...state, filters })
            setFilterCol(null)
          }}
        />
      )}
    </>
  )
}
