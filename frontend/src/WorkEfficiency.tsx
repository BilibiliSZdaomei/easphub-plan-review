import { MotionGroup } from './MotionGroup'
import {
  ArrowUpRight,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  Clock3,
  Hourglass,
  Monitor,
  Timer,
} from 'lucide-react'
import { Fragment, useEffect, useRef, useState } from 'react'
import { date, fmt, planStateLabel } from './api'
import { tr as t } from './i18n'
import MaterialTrail, { TrailDownload } from './MaterialTrail'
import type {
  Category,
  Dimension,
  FocusKey,
  FocusRow,
  Group,
  Metric,
  ReadyRound,
  ReviewReport,
  Round,
} from './reviewReport'
import { Modal } from './ui'
import './work-efficiency.css'
import { label } from './workRecordFields'

type Locate = { onLocate: (id: string, round: string, code: string) => void }
type FocusControl = { select: (k: FocusKey, page?: number) => void; pending: boolean }

const names: Record<string, [string, string]> = {
  untagged: ['未标记', 'Untagged'],
  ABOVE: ['高于上限', 'Above max'],
  BELOW: ['低于下限', 'Below min'],
  delay: ['延迟补货', 'Replenishment delay'],
  data: ['数据待核对', 'Check data'],
  AIR: ['需确认空运', 'Verify air freight'],
  NO_SEA_RANGE: ['仅减海运无法达标', 'Sea reduction insufficient'],
  NO_FLEET: ['没有装车量', 'Missing vehicle count'],
  MANUAL: ['市场需求判断', 'Market demand'],
  other: ['其他提醒', 'Other alerts'],
  clear: ['无提醒', 'No alerts'],
  turnover: ['周转提醒', 'Turnover'],
  ABC_MISSING: ['分类缺失', 'Missing class'],
  MISSING_RATE: ['缺更换率', 'Missing replacement rate'],
  COLLISION: ['分类重叠', 'Overlapping classes'],
  auto: ['终审自动处理', 'Auto at close'],
  bulk: ['批量审核', 'Bulk review'],
  single: ['单行审核', 'Single review'],
  detail: ['详情审核', 'Detail review'],
  quick: ['快捷审核', 'Quick review'],
  unknown: ['历史审核', 'Legacy review'],
  signals: ['审核提醒', 'Review alerts'],
  mean: ['平均值', 'Average'],
  median: ['中位数', 'Median'],
  p90: ['P90', 'P90'],
}
export const nameOf = (k: string) => (names[k] ? t(...names[k]) : label(k))
const count = (n: number) => fmt(n) + t(' 行', n === 1 ? ' line' : ' lines')
const saves = (n: number) => fmt(n) + t(' 次', n === 1 ? ' save' : ' saves')
const versions = (n: number) => fmt(n) + t(' 个版本', n === 1 ? ' version' : ' versions')
const samples = (n: number) => fmt(n) + t(' 次', n === 1 ? ' sample' : ' samples')
const percent = (n: number, base: number) => (base ? fmt(Math.round((1000 * n) / base) / 10) + '%' : '—')
export function duration(s: number | null) {
  if (s === null) return '—'
  if (s === 0) return '0 ' + t('秒', 's')
  if (s < 1) return fmt(Math.max(1, Math.round(s * 1000))) + ' ms'
  if (s < 59.95) return fmt(Math.round(s * 10) / 10) + t(' 秒', ' s')
  const seconds = Math.round(s),
    minutes = Math.round(s / 60)
  const part = (a: number, b: number, cn: string, en: string, cn2: string, en2: string) =>
    fmt(a) + t(cn, en) + (b ? ' ' + fmt(b) + t(cn2, en2) : '')
  if (seconds < 3600 && minutes < 60)
    return part(Math.floor(seconds / 60), seconds % 60, ' 分', 'm', ' 秒', 's')
  if (minutes < 1440) return part(Math.floor(minutes / 60), minutes % 60, ' 小时', 'h', ' 分', 'm')
  const hours = Math.round(s / 3600)
  return part(Math.floor(hours / 24), hours % 24, ' 天', 'd', ' 小时', 'h')
}

export function ReadyReviews({ rows, onLocate }: { rows: ReadyRound[] } & Locate) {
  const [more, setMore] = useState(false)
  if (!rows?.length) return null
  return (
    <section className="eff-ready" aria-label={t('待终审', 'Awaiting final review')}>
      <strong title={t('当前尚未终审的计划，不限提交日期', 'Current plans regardless of submission date')}>
        <ClipboardCheck size={17} />
        {t('当前待终审', 'Awaiting final review')} · {fmt(rows.length)}
      </strong>
      <div>
        {(more ? rows : rows.slice(0, 1)).map((r) => (
          <button key={r.version} onClick={() => onLocate(r.batch, r.version, '')}>
            <span>
              <b>{r.title}</b> · V{r.seq}
            </span>
            <span>
              {count(r.size)}
              {t(' 已审', ' reviewed')}
              {r.rejected > 0 && ' · ' + count(r.rejected) + t(' 不批准', ' declined')}
              {!r.assigned && ' · ' + t('待领取', 'Unclaimed')}
            </span>
            <span>
              {r.since && (
                <time dateTime={r.since} title={date(r.since)}>
                  {t('已等 ', 'Waiting ')}
                  {duration(Math.max(0, (Date.now() - Date.parse(r.since)) / 1000))}
                </time>
              )}
              <span>
                {t('打开计划', 'Open plan')}
                <ArrowUpRight size={15} />
              </span>
            </span>
          </button>
        ))}
      </div>
      {rows.length > 1 && (
        <button aria-expanded={more} onClick={() => setMore(!more)}>
          {more ? t('收起', 'Less') : t('全部', 'All')}
          <ChevronDown size={14} />
        </button>
      )}
    </section>
  )
}

function RoundList({ rounds, onLocate }: { rounds: Round[] } & Locate) {
  const [all, setAll] = useState(false)
  return (
    <details className="eff-list">
      <summary>
        <ChevronRight size={15} />
        {t('按计划查看', 'View plans')} · {fmt(rounds.length)}
      </summary>
      <div className="eff-plan-table">
        {(all ? rounds : rounds.slice(0, 8)).map((r) => (
          <button key={r.version} onClick={() => onLocate(r.batch, r.version, '')}>
            <span>
              <b>
                {r.title} · V{r.seq}
              </b>
              <small>
                {date(r.submitted)} · {r.warehouse} · {count(r.matched)}
              </small>
            </span>
            <span>{planStateLabel(r.state)}</span>
            <span>
              <small>{t('领取', 'Claim')}</small>
              {duration(r.claim)}
            </span>
            <span>
              <small>{t('首次审核', 'First review')}</small>
              {duration(r.first)}
            </span>
            <span>
              <small>{t('本轮结束', 'Close')}</small>
              {duration(r.close)}
            </span>
            <ArrowUpRight size={15} />
          </button>
        ))}
      </div>
      {rounds.length > 8 && (
        <button className="work-show-all" onClick={() => setAll(!all)}>
          {all ? t('收起', 'Show less') : t('查看全部', 'Show all') + ' (' + fmt(rounds.length) + ')'}
        </button>
      )}
    </details>
  )
}

function Examples({ group: g, onLocate }: { group: Category } & Locate) {
  return (
    <div className="eff-examples">
      <div>
        <b>{t('物料示例', 'Examples')}</b>
        <small>{t('优先显示反复审核和耗时较长的行', 'Repeated reviews and slower lines first')}</small>
      </div>
      {g.examples.map((r, i) => (
        <button key={r.version + r.code + i} onClick={() => onLocate(r.batch, r.version, r.code)}>
          <span>
            <b>{r.code}</b> {r.name}
            <small>
              {r.title} · V{r.seq}
            </small>
          </span>
          <span>
            {r.status ? label(r.status) : t('尚未审核', 'Pending')}
            <small>
              {nameOf(r.mode)}
              {r.edits > 1 && ' × ' + fmt(r.edits)}
              {r.trial && ' · ' + t('试算', 'Trial')}
            </small>
          </span>
          <span>
            <small>{t('提交至首审', 'First review')}</small>
            {duration(r.lag)}
          </span>
          <span>
            <small>{t('操作合计', 'Active time')}</small>
            {duration(r.sample)}
          </span>
          <ArrowUpRight size={15} />
        </button>
      ))}
      <small>
        {t('已审 ', 'Reviewed ')}
        {count(g.reviewed)} · {t('有计时 ', 'Timed ')}
        {count(g.measured)} · {t('批量 ', 'Bulk ')}
        {count(g.bulk)} · {t('快捷 ', 'Quick ')}
        {count(g.quick)} · {t('终审自动处理 ', 'Automatic ')}
        {count(g.automatic)} · {t('试算 ', 'Trial ')}
        {count(g.trial)}
      </small>
    </div>
  )
}

function FocusHistory({
  rows,
  index,
  move,
  onLocate,
}: { rows: FocusRow[]; index: number; move: (index: number) => void } & Locate) {
  const r = rows[index]
  return (
    <Modal title={t('操作记录', 'Activity history') + ' · ' + r.code} onClose={() => move(-1)} wide>
      <div className="modal-body eff-history">
        <div className="eff-history-line">
          <div>
            <strong>{r.name}</strong>
            <small>
              {r.title} · {t('截至第 ', 'Through version ')}
              {r.seq}
              {t(' 版', '')}
            </small>
          </div>
          <div className="actions">
            <button
              className="icon-button"
              aria-label={t('上一行', 'Previous line')}
              disabled={!index}
              onClick={() => move(index - 1)}
            >
              <ChevronLeft size={16} />
            </button>
            <span>
              {index + 1} / {rows.length}
            </span>
            <button
              className="icon-button"
              aria-label={t('下一行', 'Next line')}
              disabled={index === rows.length - 1}
              onClick={() => move(index + 1)}
            >
              <ChevronRight size={16} />
            </button>
          </div>
        </div>
        <MaterialTrail key={r.version + r.code} version={r.version} code={r.code} />
        <div className="eff-history-line">
          <TrailDownload version={r.version} code={r.code} />
          <button className="primary compact" onClick={() => onLocate(r.batch, r.version, r.code)}>
            {t('在计划中查看', 'Open in plan')}
            <ArrowUpRight size={15} />
          </button>
        </div>
      </div>
    </Modal>
  )
}

function FocusLines({ data, select, pending, onLocate }: { data: ReviewReport } & FocusControl & Locate) {
  const { total: g, detail: d } = data
  const [index, inspect] = useState(-1)
  const section = useRef<HTMLDivElement>(null)
  const paging = useRef(false)
  const filters = {
    revised: t('重复审核', 'Repeated'),
    exceptions: t('例外批准', 'Exceptions'),
    declined: t('不批准', 'Declined'),
    measured: t('有计时', 'Timed'),
  }
  useEffect(() => {
    if (paging.current && section.current) {
      section.current.scrollIntoView({ block: 'start' })
      paging.current = false
    }
  }, [d.page])
  function turn(page: number) {
    paging.current = true
    select(d.key, page)
  }
  return (
    <div ref={section} className="eff-focus">
      <div role="group" aria-label={t('查看审核明细', 'Explore review lines')}>
        {(Object.keys(filters) as (keyof typeof filters)[]).map((k) => (
          <button
            key={k}
            disabled={(!g[k] && d.key !== k) || pending}
            aria-expanded={d.key === k}
            onClick={() => select(d.key === k ? '' : k)}
          >
            {filters[k]} <b>{count(g[k])}</b>
            {!!g[k] && <ChevronDown size={14} />}
          </button>
        ))}
      </div>
      {d.key && (
        <div className="eff-focus-list" aria-live="polite">
          <div>
            <b>
              {filters[d.key]} · {count(d.total)}
            </b>
            {d.signals.map(([k, n]) => (
              <span key={k}>
                {nameOf(k)} {fmt(n)}
              </span>
            ))}
            <button onClick={() => select('')}>{t('收起', 'Close')}</button>
          </div>
          {d.rows.map((r, i) => (
            <button key={r.version + r.code + i} onClick={() => inspect(i)} aria-haspopup="dialog">
              <span>
                <b>{r.code}</b> {r.name}
                <small>
                  {r.title} · V{r.seq}
                </small>
              </span>
              <span>
                {r.first && r.first !== r.status && label(r.first) + ' → '}
                {label(r.status)}
                <small>
                  {r.edits > 1 ? fmt(r.edits) + t(' 次审核', ' reviews') : nameOf(r.mode)}
                  {r.handoff && t(' · 多人复核', ' · Multiple reviewers')}
                </small>
              </span>
              <span>{r.signals.map(nameOf).join(' · ')}</span>
              <span>
                <small>
                  {r.sample !== null ? t('操作合计', 'Active time') : t('提交至首审', 'To first review')}
                </small>
                {duration(r.sample ?? r.lag)}
              </span>
              <span className="eff-trail-link">
                {t('操作记录', 'History')}
                <ChevronRight size={14} />
              </span>
            </button>
          ))}
          {!d.total && (
            <p className="work-empty">{t('本期没有符合条件的物料', 'No matches in this period')}</p>
          )}
          {d.pages > 1 && (
            <div className="work-pager">
              <button
                className="work-icon"
                aria-label={t('上一页', 'Previous page')}
                disabled={pending || d.page <= 1}
                onClick={() => turn(d.page - 1)}
              >
                <ChevronLeft size={15} />
              </button>
              {d.page} / {d.pages}
              <button
                className="work-icon"
                aria-label={t('下一页', 'Next page')}
                disabled={pending || d.page >= d.pages}
                onClick={() => turn(d.page + 1)}
              >
                <ChevronRight size={15} />
              </button>
            </div>
          )}
        </div>
      )}
      {d.rows[index] && <FocusHistory rows={d.rows} index={index} move={inspect} onLocate={onLocate} />}
    </div>
  )
}

type Rank = 'lines' | 'lag' | 'active' | 'revised' | 'exceptions' | 'declined'
function MaterialGroups({ data, metric, onLocate }: { data: ReviewReport; metric: Metric } & Locate) {
  const [dim, choose] = useState<Dimension>('tags')
  const [rank, sort] = useState<Rank>('lines')
  const [open, expand] = useState('')
  const rows = data.groups[dim]
  const value = (r: Group, key: Rank) => (key === 'lag' || key === 'active' ? r[key][metric] : r[key])
  const sorted = [...rows].sort((a, b) => (value(b, rank) ?? -1) - (value(a, rank) ?? -1))
  const peak = value(sorted[0], rank) || 1
  const cols: Record<Rank, string> = {
    lines: t('物料行', 'Lines'),
    lag: t('提交至首审', 'To first review'),
    active: t('单次操作', 'Active / save'),
    revised: t('重复审核', 'Repeated'),
    exceptions: t('例外批准', 'Exceptions'),
    declined: t('不批准', 'Declined'),
  }
  const keys = Object.keys(cols) as Rank[]
  const status = (g: Group, key: Rank) =>
    key === 'lag' || key === 'active' ? duration(g[key][metric]) : fmt(g[key])
  const note = (g: Group, k: Rank) =>
    k === 'lag' || k === 'active'
      ? g[k].n
        ? k === 'lag'
          ? count(g[k].n)
          : saves(g[k].n)
        : ''
      : k === 'lines'
        ? percent(g.lines, data.total.lines)
        : percent(g[k], g.reviewed)
  return (
    <section className="panel work-block eff-matrix">
      <header>
        <h2>{t('物料审核对比', 'Material comparison')}</h2>
        <MotionGroup className="work-switch" role="group" aria-label={t('对比维度', 'Compare by')}>
          {(['tags', 'material', 'local', 'signals'] as const).map((d) => (
            <button
              key={d}
              aria-pressed={dim === d}
              onClick={() => {
                choose(d)
                expand('')
              }}
            >
              {nameOf(d)}
            </button>
          ))}
        </MotionGroup>
      </header>
      <div className="eff-sort">
        <b>{nameOf(dim)}</b>
        <select
          aria-label={t('排序指标', 'Sort by')}
          value={rank}
          onChange={(e) => sort(e.target.value as Rank)}
        >
          {keys.map((k) => (
            <option key={k} value={k}>
              {cols[k]} ↓
            </option>
          ))}
        </select>
        {keys.map((k) => (
          <button key={k} aria-pressed={rank === k} onClick={() => sort(k)}>
            {cols[k]}
            {rank === k ? ' ↓' : ''}
          </button>
        ))}
      </div>
      {sorted.map((g) => (
        <Fragment key={g.key}>
          <button
            className="eff-group"
            aria-expanded={open === g.key}
            onClick={() => expand(open === g.key ? '' : g.key)}
          >
            <span>
              <ChevronRight size={15} />
              <span>
                <b>{nameOf(g.key)}</b>
                <i>
                  <i style={{ width: Math.min(100, ((value(g, rank) ?? 0) * 100) / peak) + '%' }} />
                </i>
              </span>
            </span>
            {keys.map((k) => (
              <span key={k} data-selected={k === rank}>
                <small>{cols[k]}</small>
                <b>{status(g, k)}</b>
                <small>{note(g, k)}</small>
              </span>
            ))}
          </button>
          {open === g.key && <Examples group={g} onLocate={onLocate} />}
        </Fragment>
      ))}
      <p className="eff-caption">
        {t(
          '展开类别可定位物料。重复审核指同一行在本轮被有效保存至少两次。后三项占比按已审行计算。',
          'Expand a group to open a material. Repeated means two or more effective saves in the round. Outcome percentages use reviewed lines.',
        )}
        {(dim === 'tags' || dim === 'signals') &&
          t(' 同一行可属于多组。', ' A line can appear in several groups.')}
      </p>
    </section>
  )
}

export function WorkEfficiency({
  data,
  clock,
  onLocate,
  select,
  pending,
}: { data: ReviewReport; clock: string } & Locate & FocusControl) {
  const [stat, setStat] = useState<Metric>('mean')
  const { total: g, rounds, times, transfers } = data
  const phases = [
    ['claim', t('提交至领取', 'Submission to claim')],
    ['first', t('提交至首次审核', 'Submission to first review')],
    ['close', t('提交至本轮结束', 'Submission to close')],
  ] as const
  if (!rounds.length)
    return (
      <section className="panel work-block">
        <p className="work-empty">
          {t(
            '所选范围内没有已提交的计划版本。试试切换到其他日期或市场。',
            'No submitted versions in this range. Try another date or market.',
          )}
        </p>
      </section>
    )
  return (
    <>
      <section className="panel work-block eff-clock">
        <header>
          <div>
            <h2>{t('审核用时', 'Review time')}</h2>
            <small>
              {clock === 'plan' ? t('按计划期', 'By plan period') : t('按提交日期', 'By submission date')} ·{' '}
              {versions(rounds.length)} · {count(g.lines)}
            </small>
          </div>
          <MotionGroup className="work-switch" role="group" aria-label={t('统计方式', 'Statistic')}>
            {(['mean', 'median', 'p90'] as const).map((k) => (
              <button key={k} aria-pressed={stat === k} onClick={() => setStat(k)}>
                {nameOf(k)}
              </button>
            ))}
          </MotionGroup>
        </header>
        <div className="eff-phases">
          {phases.map(([key, title]) => {
            const time = times[key]
            return (
              <div key={key} data-empty={!time.n}>
                <span>{title}</span>
                <b>{duration(time[stat])}</b>
                <small>
                  {time.n
                    ? fmt(time.n) + ' / ' + versions(rounds.length)
                    : key === 'close'
                      ? t('暂无结束记录', 'No completed rounds')
                      : t('暂无有效记录', 'No observations')}
                </small>
              </div>
            )
          })}
        </div>
        <div className="eff-context">
          <span>
            <Clock3 size={14} />
            {t('自然时长，含夜间及等待', 'Elapsed time, includes waits and nights')}
          </span>
          {!!transfers.n && (
            <span>
              {t('转交至接手审核', 'After handoff')} <b>{duration(transfers[stat])}</b> ·{' '}
              {samples(transfers.n)}
            </span>
          )}
          <span>
            {t('全部行审完至终审', 'All decisions to final sign-off')} <b>{duration(times.final[stat])}</b> ·{' '}
            {samples(times.final.n)}
          </span>
          {!!times.resubmit.n && (
            <span>
              {t('退回至重提', 'Revision to resubmission')} <b>{duration(times.resubmit[stat])}</b> ·{' '}
              {samples(times.resubmit.n)}
            </span>
          )}
          {stat === 'p90' && (
            <span>{t('P90 表示 90% 的样本在此时间内完成', '90% of observations fall at or below P90')}</span>
          )}
          {!!data.missing && (
            <span>
              {fmt(data.missing)}
              {t(' 个版本缺少时间记录', ' versions missing timestamps')}
            </span>
          )}
        </div>
        <div className="eff-observed">
          <div>
            <Timer size={16} />
            <span>{t('单次详情操作', 'Active per detail save')}</span>
            <b>{duration(g.active[stat])}</b>
          </div>
          <div>
            <Monitor size={16} />
            <span>{t('详情加载', 'Detail request')}</span>
            <b>{duration(g.load[stat])}</b>
          </div>
          <div>
            <Hourglass size={16} />
            <span>{t('操作计时样本', 'Timed saves')}</span>
            <b>{saves(g.active.n)}</b>
          </div>
        </div>
        <p className="eff-caption">
          {g.active.n
            ? t(
                '只统计保存成功的详情审核。切到后台或 30 秒无操作即暂停，加载单独计算。',
                'Only saved detail reviews. Pauses in the background or after 30 seconds idle. Loading is timed separately.',
              )
            : t(
                '暂无详情计时。新版从下一次详情审核保存开始记录，历史、快捷与批量审核不估算操作时长。',
                'No detail samples yet. Timing starts with new detail saves. Past, quick and bulk actions have no estimated active time.',
              )}
        </p>
        <RoundList rounds={rounds} onLocate={onLocate} />
        <FocusLines data={data} onLocate={onLocate} select={select} pending={pending} />
      </section>
      <MaterialGroups data={data} metric={stat} onLocate={onLocate} />
    </>
  )
}
