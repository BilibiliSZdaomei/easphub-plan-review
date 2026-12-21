import { MotionGroup } from './MotionGroup'
import {
  ArrowUpRight,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  LayoutList,
  Search,
  SlidersHorizontal,
  Timer,
  X,
} from 'lucide-react'
import { loadPage } from './workspace/loadPage'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, date, fmt } from './api'
import { getLanguage, tr, useLanguage } from './i18n'
import RefreshButton from './RefreshButton'
import type { FocusKey } from './reviewReport'
import { canReview } from './roles'
import { Modal, Notice } from './ui'
import './usage-insights.css'
import { useRefreshQuery } from './useRefreshQuery'
import { usePlanVisibility } from './plan/usePlanVisibility'
import WarehouseLabel, { WarehouseSelect } from './WarehouseLabel'
import { AnalysisFilters, AnalysisTabs } from './AnalysisControls'
import { restricted, type Query, type Lens, type Choices, type Analysis } from './insightFields'
import { ReadyReviews, WorkEfficiency } from './WorkEfficiency'
import WorkFigures from './WorkFigures'
import WorkloadTrend, { type Interval } from './WorkloadTrend'
import WorkOutcome, { ratio, ReviewDecisions } from './WorkOutcome'
import { WorkQuality } from './WorkQuality'
import {
  dateSpan,
  label,
  metrics,
  tagKeys,
  type CountMap,
  type Range,
  type WorkReport,
  type WorkResponse,
  type WorkRole,
  type WorkRow,
  type WorkScope,
} from './workRecordFields'
import WorkVolume from './WorkVolume'

const AnalysisPanel = loadPage(() => import('./WorkAnalysis'), ReportLoading)

function ReportLoading() {
  return (
    <div className="work-loading" role="status" aria-label={tr('正在读取工作记录', 'Loading work records')}>
      <div className="work-figure-skeleton" />
      <div className="work-hero">
        <i />
        <i />
      </div>
    </div>
  )
}

type Props = {
  scope: WorkScope
  user: { id: string; roles: string[] }
  warehouses: { market: string; name: string }[]
  onLocate: (batch: string, round: string, code: string) => void
}
type TeamView = 'all' | 'market' | 'person'
type Filters = Query & {
  efficiency?: boolean
  focus?: FocusKey
  role: WorkRole
  teamView: TeamView
  preset: Range
  offset: number
  start: string
  end: string
  clock: string
  chartInterval?: Interval
  market: string
  person: string
  local: string
  material: string
  tag: string
  metric: string
  q: string
  sku: string
  page: number
}
function Select({
  value,
  onChange,
  title,
  children,
}: {
  value: string
  onChange: (v: string) => void
  title: string
  children: ReactNode
}) {
  return (
    <label className="work-select">
      <span>{title}</span>
      <select aria-label={title} value={value} onChange={(e) => onChange(e.target.value)}>
        {children}
      </select>
    </label>
  )
}
function Block({
  title,
  action,
  children,
  wide = false,
}: {
  title: string
  action?: ReactNode
  children: ReactNode
  wide?: boolean
}) {
  return (
    <section className={'panel work-block' + (wide ? ' work-wide' : '')}>
      <header>
        <h2>{title}</h2>
        {action}
      </header>
      {children}
    </section>
  )
}
function Empty() {
  return <p className="work-empty">{tr('暂无记录', 'No records')}</p>
}
function Distribution({ counts, total }: { counts: CountMap; total: number }) {
  const [expanded, setExpanded] = useState(false)
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  return entries.length ? (
    <div className="work-distribution">
      {(expanded ? entries : entries.slice(0, 6)).map(([k, n]) => (
        <div className="work-distribution-row" key={k}>
          <span>{label(k)}</span>
          <i aria-hidden="true">
            <b style={{ width: (100 * n) / Math.max(1, total) + '%' }} />
          </i>
          <small>
            {fmt(n)} {tr('行', 'lines')} · {ratio(n, total)}
          </small>
        </div>
      ))}
      {entries.length > 6 && (
        <button className="work-show-all" onClick={() => setExpanded(!expanded)}>
          {expanded
            ? tr('收起', 'Show less')
            : tr('查看全部分类', 'All classes') + ' (' + entries.length + ')'}
        </button>
      )}
    </div>
  ) : (
    <Empty />
  )
}
function MissingVolume({ row, close, saved }: { row: WorkRow; close: () => void; saved: () => void }) {
  const [amount, setAmount] = useState(''),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false)
  return (
    <Modal title={tr('补录单件体积', 'Add packed unit volume')} onClose={close} closeDisabled={busy}>
      <form
        className="modal-body work-fill"
        onSubmit={async (e) => {
          e.preventDefault()
          if (busy) return
          setBusy(true)
          setError('')
          try {
            await api('/versions/' + row.version + '/missing-volume', { code: row.code, unit_cm3: amount })
            saved()
          } catch (e) {
            setError((e as Error).message)
          } finally {
            setBusy(false)
          }
        }}
      >
        <strong>
          {row.code} · {row.name}
        </strong>
        <label>
          {tr('单件包装体积（cm³）', 'Packed volume per unit (cm³)')}
          <input
            required
            autoFocus
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
        </label>
        <small>
          {tr('生效日期', 'Effective date')} {row.as_of}
        </small>
        {error && <Notice message={error} tone="error" />}
        <div className="actions">
          <button type="button" className="secondary" onClick={close} disabled={busy}>
            {tr('取消', 'Cancel')}
          </button>
          <button className="primary" disabled={busy}>
            {tr('保存', 'Save')}
          </button>
        </div>
      </form>
    </Modal>
  )
}

export default function UsageInsights({ scope, user, warehouses, onLocate }: Props) {
  useLanguage()
  const team = scope === 'team',
    reviewer = canReview(user.roles),
    memoryKey = (team ? 'plan.work.v2.' : 'plan.work.v1.') + user.id + '.' + scope
  const [f, set] = useState<Filters>(() => {
    const role = team ? 'combined' : reviewer ? 'reviewer' : 'planner'
    const defaults: Filters = {
      role,
      teamView: 'all',
      preset: 'month',
      offset: 0,
      ...dateSpan('month'),
      clock: 'activity',
      market: '',
      person: '',
      local: '',
      material: '',
      tag: '',
      metric: team ? 'involved' : role === 'planner' ? 'submitted' : 'review',
      q: '',
      sku: '',
      page: 1,
    }
    try {
      const requested = new URLSearchParams(location.search).get('work')
      if (requested === 'efficiency') return { ...defaults, efficiency: true }
      if (
        requested &&
        ['materials', 'rules', 'collaboration', 'experience', 'versions', 'outcomes'].includes(requested) &&
        (team || !restricted(requested))
      )
        return {
          ...defaults,
          analysis: requested as Lens,
          dimension: requested === 'rules' ? 'signals' : requested === 'outcomes' ? 'decision' : 'tags',
        }
      const previous = JSON.parse(sessionStorage.getItem(memoryKey) || 'null')
      if (previous && (team || previous.role === 'planner' || (reviewer && previous.role === 'reviewer'))) {
        const restored = {
          ...defaults,
          ...previous,
          chartInterval:
            previous.chartInterval ??
            (['week', 'quarter'].includes(previous.interval) ? previous.interval : undefined),
          ...(previous.preset === 'custom' ? {} : dateSpan(previous.preset, previous.offset)),
        }
        if (team)
          return {
            ...restored,
            role: 'combined',
            teamView: ['all', 'market', 'person'].includes(restored.teamView) ? restored.teamView : 'all',
            clock: 'activity',
            local: restored.analysis ? restored.local : '',
            material: restored.analysis ? restored.material : '',
            tag: restored.analysis ? restored.tag : '',
          }
        return restored
      }
    } catch {
      /* storage is optional */
    }
    return defaults
  })
  useEffect(() => {
    const url = new URL(location.href)
    if (url.searchParams.has('work')) {
      url.searchParams.delete('work')
      window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash)
    }
  }, [])
  const returnKey = memoryKey + '.recordReturn'
  const [back] = useState<{
    dim: 'local' | 'material' | 'tags'
    expanded: boolean
    stage: string
    group?: string
    exact?: boolean
  } | null>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(returnKey) || 'null')
    } catch {
      return null
    }
  })
  useEffect(() => {
    try {
      sessionStorage.removeItem(returnKey)
    } catch {
      /* storage is optional */
    }
  }, [returnKey])
  const [dim, setDim] = useState<'local' | 'material' | 'tags'>(back?.dim ?? 'local'),
    [fill, setFill] = useState<WorkRow | null>(null)
  const [expanded, setExpanded] = useState(back?.expanded ?? false),
    [recordsOpen, setRecordsOpen] = useState(!!back)
  const [cohort, setCohort] = useState(back?.group ?? '')
  const [exactNote, setExactNote] = useState(back?.exact ?? false)
  const [missingStage, setMissingStage] = useState(back?.stage ?? '')
  const [search, setSearch] = useState(f.q)
  const patch = (changes: Partial<Filters>) => set((prev) => ({ ...prev, page: 1, ...changes }))
  useEffect(() => {
    try {
      sessionStorage.setItem(memoryKey, JSON.stringify(f))
    } catch {
      /* storage is optional */
    }
  }, [f, memoryKey])
  useEffect(() => {
    if (search === f.q) return
    const id = window.setTimeout(() => set((prev) => ({ ...prev, q: search, sku: '', page: 1 })), 260)
    return () => clearTimeout(id)
  }, [search, f.q])
  const planner = f.role === 'planner',
    valid = !!f.start && !!f.end && f.start <= f.end
  const { role, teamView, start, end, clock, local, material, tag, metric, q, sku, page } = f
  const markets = Array.from(new Set(warehouses.map((w) => (w.market === 'GB' ? 'UK' : w.market))))
  const directory = useRefreshQuery<WorkReport['options']['people']>(
    team && teamView === 'person' ? '/work-records/people' : null,
  )
  const people = directory.data ?? []
  const market = team ? (teamView === 'market' && markets.includes(f.market) ? f.market : '') : f.market
  const person = team && teamView === 'person' && people.some((p) => p.id === f.person) ? f.person : ''
  const choosing = team && ((teamView === 'market' && !market) || (teamView === 'person' && !person))
  const span = (Date.parse(end) - Date.parse(start)) / 86400000 + 1
  const interval =
    f.chartInterval ?? (span <= 42 ? 'day' : span <= 140 ? 'week' : span <= 730 ? 'month' : 'quarter')
  const analysis = f.analysis || ''
  const restrictedView = restricted(analysis)
  const efficiency = !analysis && !!f.efficiency
  const dimension = f.dimension || 'tags'
  function choose(lens: Lens | '', efficiency = false) {
    setRecordsOpen(false)
    patch({
      analysis: lens,
      efficiency,
      focus: '',
      dimension: lens === 'rules' ? 'signals' : lens === 'outcomes' ? 'decision' : 'tags',
      ...(team && restricted(lens) && f.teamView === 'person' ? { teamView: 'all', person: '' } : {}),
      ...(!lens && team ? { local: '', material: '', tag: '' } : {}),
    })
  }
  const params = new URLSearchParams({
    efficiency: String(efficiency),
    scope,
    role,
    start,
    end,
    clock,
    interval,
    market,
    person,
    local,
    material,
    tag,
    include_detail: String(recordsOpen),
  })
  if (analysis) {
    params.set('analysis', analysis)
    params.set('dimension', dimension)
    params.set('size', f.size || '')
    params.set('standard', f.standard || '')
    params.set('warehouse', f.warehouse || '')
  }
  if (efficiency && f.focus) {
    params.set('focus', f.focus)
    params.set('page', String(page))
  }
  if (recordsOpen && !analysis)
    for (const [key, value] of Object.entries({
      metric,
      q,
      sku,
      cohort,
      exact_note: String(exactNote),
      page: String(page),
      volume_stage: metric === 'missing' ? missingStage : '',
    }))
      params.set(key, value)
  const path = valid && !choosing ? '/work-records?' + params : null
  const {
    data: fresh,
    lastData,
    error,
    refresh,
    pending,
  } = useRefreshQuery<
    | WorkResponse
    | {
        ready: WorkReport['ready']
        options: WorkReport['options'] & Choices
        analysis: Analysis
      }
  >(path)
  const summaryKey = JSON.stringify([
    analysis,
    dimension,
    f.size,
    f.standard,
    f.warehouse,
    efficiency,
    scope,
    role,
    start,
    end,
    clock,
    interval,
    market,
    person,
    local,
    material,
    tag,
  ])
  const lastSummary = useRef('')
  useEffect(() => {
    if (fresh) lastSummary.current = summaryKey
  }, [fresh, summaryKey])
  const response = fresh ?? (path && !error && summaryKey === lastSummary.current ? lastData : undefined)
  const data = response && 'counts' in response ? response : undefined
  usePlanVisibility(data ? [
    ...data.oldest.map(r => r.batch),
    ...(recordsOpen ? data.detail.rows.map(r => r.batch) : []),
    ...(fill ? [fill.batch] : []),
  ] : [], missing => {
    if (fill && missing.has(fill.batch)) setFill(null)
    if (!pending) void refresh()
  })
  const dirs = response ?? lastData
  const marketName = (code: string) =>
    /^[A-Z]{2}$|^\d{3}$/.test(code)
      ? new Intl.DisplayNames(getLanguage(), { type: 'region' }).of(code === 'UK' ? 'GB' : code) || code
      : code || '—'
  function selectRecords(metric: string, stage = '', group = '', term?: string) {
    setExactNote(term !== undefined && (metric === 'rejected' || metric === 'returned'))
    setCohort(group)
    setSearch(term ?? '')
    patch({ metric, q: term ?? '', sku: '' })
    setMissingStage(stage)
    setRecordsOpen(true)
  }
  const range = (preset: Range, offset = 0) =>
    patch({ preset, offset, ...(preset === 'custom' ? {} : dateSpan(preset, offset)) })
  const switchRole = (role: WorkRole) => {
    setSearch('')
    patch({ role, person: '', q: '', sku: '', metric: role === 'planner' ? 'submitted' : 'review' })
  }
  const c = data?.counts
  function navDays(direction: number) {
    if (f.preset !== 'custom') range(f.preset, f.offset + direction)
  }
  const t = (a: string, b: string) => tr(a, b)
  const choices = teamView === 'market' ? markets.map((id) => ({ id, name: marketName(id) })) : people
  function selectScope(teamView: TeamView, value?: string) {
    setSearch('')
    setMissingStage('')
    setRecordsOpen(false)
    patch({
      warehouse: '',
      standard: '',
      teamView,
      metric: 'involved',
      q: '',
      sku: '',
      ...(value === undefined ? {} : teamView === 'market' ? { market: value } : { person: value }),
    })
  }
  const classOptions = (kind: 'local' | 'material') =>
    Array.from(new Set([...(dirs?.options[kind] ?? []), ...(f[kind] ? [f[kind]] : [])])).sort()
  const openLine = (r: WorkRow) => {
    try {
      sessionStorage.setItem(
        returnKey,
        JSON.stringify({ dim, expanded, stage: missingStage, group: cohort, exact: exactNote }),
      )
    } catch {
      /* optional */
    }
    onLocate(r.batch, r.version, r.code)
  }
  const roleTabs = !team && reviewer && (
    <MotionGroup className="work-switch" aria-label={t('工作角色', 'Work role')}>
      {(['planner', 'reviewer'] as const).map((k) => (
        <button key={k} aria-pressed={role === k} onClick={() => switchRole(k)}>
          {k === 'planner' ? t('计划员', 'Planner') : t('复审员', 'Reviewer')}
        </button>
      ))}
    </MotionGroup>
  )
  const advanced = [local, material, tag, clock === 'plan' ? 'plan' : ''].filter(Boolean).length
  const rangeLabel = valid
    ? new Intl.DateTimeFormat(
        getLanguage(),
        f.preset === 'month'
          ? { year: 'numeric', month: 'long', timeZone: 'UTC' }
          : { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' },
      ).formatRange(new Date(start + 'T00:00:00Z'), new Date(end + 'T00:00:00Z'))
    : '—'
  const applied = [
    { key: 'local', title: label('local'), value: local },
    { key: 'material', title: label('material'), value: material },
    { key: 'tag', title: label('tags'), value: tag },
  ].filter((item) => item.value)
  const lineUnit = t(' 行', ' lines')
  const emptyTeam = team && c && !Object.values(c).some(Boolean)
  const waitingDays = (at: string) => Math.max(0, Math.floor((Date.now() - Date.parse(at)) / 86400000))
  return (
    <main className="work-records">
      <div className="page-heading">
        <h1>{team ? t('团队工作记录', 'Team work records') : t('我的工作记录', 'My work records')}</h1>
        <div className="actions">
          {roleTabs}
          {(!choosing || teamView === 'person') && (
            <RefreshButton
              label={t('刷新工作记录', 'Refresh records')}
              pending={pending || directory.pending}
              onRefresh={choosing || directory.error ? directory.refresh : refresh}
            />
          )}
        </div>
      </div>
      <MotionGroup className="eff-tabs" role="group" aria-label={t('工作记录视图', 'Work record view')}>
        <button aria-pressed={!efficiency && !analysis} onClick={() => choose('')}>
          <LayoutList size={16} />
          {t('工作概览', 'Overview')}
        </button>
        <button aria-pressed={efficiency} onClick={() => choose('', true)}>
          <Timer size={16} />
          {t('审核效率', 'Review efficiency')}
        </button>
        <AnalysisTabs team={team} selected={analysis} choose={choose} />
      </MotionGroup>
      <section
        className={'work-filters' + (team ? ' work-team-filters' : '')}
        aria-label={t('统计筛选', 'Report filters')}
      >
        <div className="work-filter-line">
          {team && (
            <div className="work-team-scope">
              <MotionGroup
                className="work-scope-tabs"
                role="group"
                aria-label={t('查看范围', 'Report scope')}
              >
                {(['all', 'market', 'person'] as const)
                  .filter((v) => !restrictedView || v !== 'person')
                  .map((v, i) => (
                    <button
                      type="button"
                      key={v}
                      aria-pressed={teamView === v}
                      onClick={() => selectScope(v)}
                    >
                      {[t('全部', 'All'), t('按市场', 'By market'), t('按人员', 'By person')][i]}
                    </button>
                  ))}
              </MotionGroup>
              {teamView === 'market' && market && (
                <WarehouseSelect
                  aria-label={t('市场', 'Market')}
                  market={market}
                  value={market}
                  onChange={(e) => selectScope('market', e.target.value)}
                >
                  <option value="">{t('选择市场', 'Choose a market')}</option>
                  {choices.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </WarehouseSelect>
              )}
              {teamView === 'person' && person && (
                <select
                  aria-label={t('人员', 'Person')}
                  value={person}
                  onChange={(e) => selectScope('person', e.target.value)}
                >
                  <option value="">{t('选择人员', 'Choose a person')}</option>
                  {choices.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                  {!choices.some((p) => p.id === person) && (
                    <option value={person}>
                      {dirs?.options.people.find((p) => p.id === person)?.name ||
                        t('已选人员', 'Selected person')}
                    </option>
                  )}
                </select>
              )}
            </div>
          )}
          <div className="work-period-controls">
            <MotionGroup className="work-range" role="group" aria-label={t('时间范围', 'Date range')}>
              {(['week', 'month', 'quarter', 'custom'] as const).map((k, i) => (
                <button key={k} aria-pressed={f.preset === k} onClick={() => range(k)}>
                  {[t('周', 'Week'), t('月', 'Month'), t('季度', 'Quarter'), t('自选', 'Custom')][i]}
                </button>
              ))}
            </MotionGroup>
            <div className="work-date">
              {f.preset === 'custom' ? (
                <>
                  <input
                    type="date"
                    aria-label={t('开始日期', 'Start date')}
                    value={start}
                    onChange={(e) => patch({ start: e.target.value })}
                  />
                  <span>–</span>
                  <input
                    type="date"
                    aria-label={t('结束日期', 'End date')}
                    value={end}
                    onChange={(e) => patch({ end: e.target.value })}
                  />
                </>
              ) : (
                <>
                  <button
                    className="work-icon"
                    aria-label={t('上一期', 'Previous period')}
                    onClick={() => navDays(-1)}
                  >
                    <ChevronLeft size={15} />
                  </button>
                  <span>
                    <CalendarDays size={15} />
                    {rangeLabel}
                  </span>
                  <button
                    className="work-icon"
                    aria-label={t('下一期', 'Next period')}
                    onClick={() => navDays(1)}
                  >
                    <ChevronRight size={15} />
                  </button>
                </>
              )}
            </div>
          </div>
          {!team && (
            <div className="work-filter-picks">
              <select
                aria-label={t('市场', 'Market')}
                value={market}
                onChange={(e) => patch({ market: e.target.value })}
              >
                <option value="">{t('全部市场', 'All markets')}</option>
                {markets.map((k) => (
                  <option key={k} value={k}>
                    {marketName(k)}
                  </option>
                ))}
              </select>
              <button
                className="work-filter-toggle"
                aria-expanded={expanded}
                aria-controls="work-extra-filters"
                onClick={() => setExpanded(!expanded)}
              >
                <SlidersHorizontal size={15} />
                {t('筛选', 'Filters')}
                {advanced > 0 && <b>{advanced}</b>}
              </button>
            </div>
          )}
        </div>
        {analysis && !choosing && (
          <AnalysisFilters
            team={team}
            filters={f}
            patch={patch}
            choices={dirs && 'analysis' in dirs ? dirs.options : undefined}
          />
        )}
        {!team && expanded && (
          <div className="work-advanced" id="work-extra-filters">
            <Select title={t('日期口径', 'Date basis')} value={clock} onChange={(clock) => patch({ clock })}>
              <option value="activity">
                {efficiency || analysis ? t('提交日期', 'Submission date') : t('业务发生日', 'Activity date')}
              </option>
              <option value="plan">{t('计划周期', 'Plan period')}</option>
            </Select>
            {(['local', 'material'] as const).map((k) => (
              <Select key={k} title={label(k)} value={f[k]} onChange={(v) => patch({ [k]: v })}>
                <option value="">{t('全部', 'All')}</option>
                {classOptions(k).map((v) => (
                  <option key={v} value={v}>
                    {label(v)}
                  </option>
                ))}
              </Select>
            ))}
            <Select title={label('tags')} value={tag} onChange={(tag) => patch({ tag })}>
              <option value="">{t('全部', 'All')}</option>
              {(analysis ? ['ordinary', ...tagKeys] : tagKeys).map((k) => (
                <option key={k} value={k}>
                  {label(k)}
                </option>
              ))}
            </Select>
          </div>
        )}
        {!team && (advanced > 0 || market) && (
          <div className="work-filter-summary">
            {applied.map((item) => (
              <button
                type="button"
                key={item.key}
                onClick={() => patch({ [item.key]: '' })}
                aria-label={t('移除', 'Remove') + ' ' + item.title + ' ' + label(item.value)}
              >
                {item.title} · {label(item.value)} <X size={12} />
              </button>
            ))}
            {clock === 'plan' && (
              <button type="button" onClick={() => patch({ clock: 'activity' })}>
                {t('按计划周期', 'By plan period')} <X size={12} />
              </button>
            )}
            <button
              type="button"
              className="work-clear"
              onClick={() =>
                patch({ market: '', person: '', local: '', material: '', tag: '', clock: 'activity' })
              }
            >
              {t('清除筛选', 'Clear filters')}
            </button>
          </div>
        )}
      </section>
      {!valid ? (
        <Notice message={t('请选择有效的起止日期', 'Select a valid date range')} raw />
      ) : error ? (
        <Notice message={error} tone="error" />
      ) : null}
      {teamView === 'person' && directory.error && <Notice message={directory.error} tone="error" />}
      <div className="work-results" aria-busy={pending || directory.pending}>
        {choosing && (
          <section className="work-directory">
            <h2>
              {teamView === 'market' ? t('选择市场', 'Choose a market') : t('选择人员', 'Choose a person')}
            </h2>
            {choices.length ? (
              <ul>
                {choices.map((p) => (
                  <li key={p.id}>
                    <button type="button" onClick={() => selectScope(teamView, p.id)}>
                      {teamView === 'market' ? <WarehouseLabel market={p.id} name={p.name} /> : p.name}
                      <ChevronRight size={15} aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              !directory.error && (
                <p role="status" className="work-empty">
                  {teamView === 'person' && !directory.data
                    ? t('正在读取人员…', 'Loading people…')
                    : teamView === 'market'
                      ? t('暂无授权市场', 'No markets available')
                      : t('暂无可选人员', 'No people available')}
                </p>
              )
            )}
          </section>
        )}
        {!response && !choosing && valid && !error && <ReportLoading />}
        {response && 'analysis' in response && path && (
          <AnalysisPanel
            data={response.analysis}
            dimension={dimension}
            setDimension={(dimension) => patch({ dimension })}
            onLocate={onLocate}
            choose={choose}
            path={path}
            refresh={refresh}
          />
        )}
        {response && !analysis && <ReadyReviews rows={response.ready} onLocate={onLocate} />}
        {response && 'efficiency' in response && (
          <WorkEfficiency
            key={summaryKey}
            data={response.efficiency}
            clock={clock}
            onLocate={onLocate}
            select={(focus, page = 1) => patch({ focus, page })}
            pending={pending}
          />
        )}
        {data && c && (
          <>
            <WorkFigures counts={c} role={role} />
            {emptyTeam ? (
              <p className="work-empty">{t('所选范围暂无工作记录', 'No work recorded in this scope')}</p>
            ) : (
              <>
                <div className="work-hero">
                  <WorkloadTrend
                    key={[role, start, end, clock, interval].join('/')}
                    trend={data.trend}
                    planner={planner}
                    combined={team}
                    interval={interval}
                    onInterval={(chartInterval) => patch({ chartInterval })}
                    start={start}
                    end={end}
                    clock={clock}
                  />
                  <WorkVolume
                    key={role}
                    data={data}
                    planner={planner}
                    combined={team}
                    onMissing={(stage) => selectRecords('missing', stage)}
                  />
                </div>
                <WorkOutcome key={summaryKey} report={data.first_round} planner={planner} combined={team} />
                <WorkQuality
                  data={data}
                  reviewer={role === 'reviewer'}
                  open={(metric, group, term) => selectRecords(metric, '', group, term)}
                />
                <div className="work-grid">
                  <Block
                    title={t('物料分布', 'Material mix')}
                    action={
                      <select
                        aria-label={t('分类维度', 'Classification dimension')}
                        value={dim}
                        onChange={(e) => setDim(e.target.value as typeof dim)}
                      >
                        {(['local', 'material', 'tags'] as const).map((k) => (
                          <option key={k} value={k}>
                            {label(k)}
                          </option>
                        ))}
                      </select>
                    }
                  >
                    <Distribution
                      key={dim}
                      counts={data.distribution[dim]}
                      total={team ? c.involved : planner ? c.first + c.resubmitted : c.review}
                    />
                    {dim === 'tags' && (
                      <small className="work-caption">
                        {t('同一行可属于多个类别。', 'A line can have multiple tags.')}
                      </small>
                    )}
                  </Block>
                  {!planner && <ReviewDecisions counts={c} />}
                  <Block
                    title={
                      planner || team
                        ? t('退回次数较多的物料', 'Frequently returned materials')
                        : t('不批准次数较多的物料', 'Frequently declined materials')
                    }
                  >
                    {data.frequent.length ? (
                      <div className="work-list">
                        {data.frequent.map((r) => (
                          <div className="work-list-row" key={r.code}>
                            <span>
                              {r.code}
                              <small>{r.name}</small>
                            </span>
                            <b>
                              {fmt(r.count)}
                              {t(' 次', ' times')}
                            </b>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <Empty />
                    )}
                  </Block>
                  <Block title={t('等待最久的计划', 'Longest-waiting plans')}>
                    {data.oldest.length ? (
                      <div className="work-list">
                        {data.oldest.map((r) => (
                          <div className="work-list-row" key={r.batch + r.kind}>
                            <span>
                              {r.title}
                              <small>
                                {label(r.kind)} · V{r.seq} · {fmt(waitingDays(r.at))}
                                {t(' 天', ' days')} · {date(r.at)}
                              </small>
                            </span>
                            <b>
                              {fmt(r.count)}
                              {lineUnit}
                            </b>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <Empty />
                    )}
                  </Block>
                  {!planner && (
                    <Block
                      wide
                      title={t('复审交接', 'Review handoffs')}
                      action={
                        <small>
                          {fmt(c.transfers)}
                          {t(' 次', ' transfers')}
                        </small>
                      }
                    >
                      {data.transfers.length ? (
                        <table>
                          <thead>
                            <tr>
                              {[
                                t('计划', 'Plan'),
                                t('交接时间', 'Handed over'),
                                t('转交', 'Handoff'),
                                t('交接时已审 / 待审', 'Reviewed / pending at handoff'),
                              ].map((s) => (
                                <th key={s}>{s}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {data.transfers.map((r) => (
                              <tr key={r.version + r.at}>
                                <td>
                                  {r.title} · V{r.seq}
                                </td>
                                <td>{date(r.at)}</td>
                                <td>
                                  {r.from_name || '—'} → {r.to_name || '—'}
                                </td>
                                <td>
                                  {fmt(r.reviewed)} / {fmt(r.pending)}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      ) : (
                        <Empty />
                      )}
                    </Block>
                  )}
                </div>
              </>
            )}
          </>
        )}
      </div>
      {recordsOpen && (
        <Modal title={t('物料记录', 'Material records')} onClose={() => setRecordsOpen(false)} wide>
          <div className="modal-body work-records work-detail-modal">
            <section className="work-block work-detail">
              <header>
                <span>{fresh && data ? fmt(data.detail.total) + lineUnit : '—'}</span>
                {missingStage && (
                  <span>
                    {t('缺包装体积', 'Missing packed volume')} · {label(missingStage)}
                  </span>
                )}
              </header>
              <div className="work-detail-controls">
                <select
                  aria-label={t('明细类型', 'Detail metric')}
                  value={metric}
                  onChange={(e) => selectRecords(e.target.value)}
                >
                  {metrics[role].map((k) => (
                    <option key={k} value={k}>
                      {label(k)}
                    </option>
                  ))}
                </select>
                <label>
                  <Search size={15} />
                  <input
                    placeholder={t('物料、计划或批注', 'Material, plan or note')}
                    value={search}
                    onChange={(e) => {
                      setExactNote(false)
                      setSearch(e.target.value)
                    }}
                  />
                </label>
                {exactNote && (
                  <button className="text-button" onClick={() => selectRecords(metric)}>
                    {search ? t('取消精确匹配', 'Clear exact match') : t('仅未填意见 ×', 'No note only ×')}
                  </button>
                )}
                {cohort && (
                  <button className="text-button" onClick={() => selectRecords(metric)}>
                    {t('取消分组筛选', 'Clear group')}
                  </button>
                )}
              </div>
              {error && <Notice message={error} tone="error" />}
              {!fresh && !error && (
                <p role="status" className="work-empty">
                  {t('正在读取记录…', 'Loading records…')}
                </p>
              )}
              {fresh &&
                data &&
                (data.detail.rows.length ? (
                  <div className="work-table-scroll">
                    <table>
                      <thead>
                        <tr>
                          {[
                            t('物料', 'Material'),
                            t('计划 / 版本', 'Plan / round'),
                            t('记录时间', 'Recorded at'),
                            t('操作人', 'Actor'),
                            t('结果 / 批注', 'Outcome / note'),
                          ].map((s) => (
                            <th key={s}>{s}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {data.detail.rows.map((r, i) => (
                          <tr key={r.version + r.code + r.event + i}>
                            <td>
                              <button onClick={() => openLine(r)}>
                                {r.code} <ArrowUpRight size={12} />
                              </button>
                              <small>{r.name}</small>
                            </td>
                            <td>
                              {r.title}
                              <small>
                                {marketName(r.market)} · {r.warehouse} · {r.standard} · V{r.seq} · {r.period}
                              </small>
                            </td>
                            <td>{date(r.at)}</td>
                            <td>{r.actor || '—'}</td>
                            <td>
                              {r.status ? label(r.status) : label(r.kind)}
                              {r.note && <small>{r.note}</small>}
                              {r.missing && metric === 'missing' && data.can_fill && (
                                <button className="text-button" onClick={() => setFill(r)}>
                                  {t('补录体积', 'Add volume')}
                                </button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <Empty />
                ))}
              {fresh && data && data.detail.pages > 1 && (
                <div className="work-pager">
                  <button
                    className="work-icon"
                    aria-label={t('上一页', 'Previous page')}
                    disabled={data.detail.page <= 1}
                    onClick={() => patch({ page: data.detail.page - 1 })}
                  >
                    <ChevronLeft size={17} />
                  </button>
                  {data.detail.page} / {data.detail.pages}
                  <button
                    className="work-icon"
                    aria-label={t('下一页', 'Next page')}
                    disabled={data.detail.page >= data.detail.pages}
                    onClick={() => patch({ page: data.detail.page + 1 })}
                  >
                    <ChevronRight size={17} />
                  </button>
                </div>
              )}
            </section>
          </div>
        </Modal>
      )}
      {data && !emptyTeam && (
        <div className="work-foot">
          <button
            type="button"
            className="work-drill"
            onClick={() => selectRecords(team ? 'involved' : planner ? 'submitted' : 'review')}
          >
            {t('查看物料记录', 'View material records')}
          </button>
          {!!data.counts.legacy && (
            <p>
              {t('历史记录不全', 'Incomplete historical evidence')} · {fmt(data.counts.legacy)}
              {lineUnit} ·{' '}
              {t('部分记录缺少姓名、时间或批注次数。', 'Some records lack a name, time or note count.')}
            </p>
          )}
          {(!team || teamView !== 'market') && (
            <span>
              {t('页面访问次数（保留近 30 天）', 'Page visits (last 30 days available)')}{' '}
              {data.visits.from <= data.visits.to
                ? fmt(data.visits.count) + ' · ' + data.visits.from + ' – ' + data.visits.to
                : '—'}
            </span>
          )}
        </div>
      )}
      {fill && (
        <MissingVolume
          row={fill}
          close={() => setFill(null)}
          saved={() => {
            setFill(null)
            void refresh()
          }}
        />
      )}
    </main>
  )
}
