import { Fragment, useState, type ReactNode } from 'react'
import { ArrowUpRight, ChevronDown } from 'lucide-react'
import { tr as t, getLanguage } from './i18n'
import { reasonLabel } from './api'
import { duration, nameOf } from './WorkEfficiency'
import {
  dimensions,
  fraction,
  num,
  ratio,
  title,
  type Analysis,
  type Example,
  type Lens,
  type Locate,
  type Totals,
} from './insightFields'
import ProductExperience from './ProductExperience'
import ReleaseFollowUp from './ReleaseFollowUp'
type Choose = (v: Lens) => void

type Cell = [string, ReactNode, string?]
function summary(rows: Cell[]) {
  return (
    <div className="wi-summary">
      {rows.map(([name, value, note]) => (
        <div key={name}>
          <span>{name}</span>
          <strong>{value}</strong>
          <small>{note}</small>
        </div>
      ))}
    </div>
  )
}
const metric = (name: string, n: number, d: number): Cell => [name, ratio(n, d), fraction(n, d)]
function bar(n: number, d: number) {
  return (
    <span className="wi-rate" title={fraction(n, d)}>
      {d > 0 && (
        <i>
          <b style={{ width: Math.min(100, (100 * (n || 0)) / d) + '%' }} />
        </i>
      )}
      {ratio(n, d)}
    </span>
  )
}
function groupLabel(dimension: string, key: string) {
  if (dimension === 'market' && /^[A-Z]{2}$/.test(key))
    return new Intl.DisplayNames(getLanguage(), { type: 'region' }).of(key === 'UK' ? 'GB' : key)
  if (dimension === 'signals') return nameOf(key)
  if (dimension === 'value' && key !== 'unknown')
    return (
      { high: t('高货值', 'High'), medium: t('中货值', 'Medium'), low: t('低货值', 'Low') } as Record<
        string,
        string
      >
    )[key]
  return title(key)
}
function detail(r: Totals) {
  return (
    <span title={fraction(r.active.n, r.decided)}>
      {r.active.n ? num(r.active.mean!) + ' ' + t('秒', 's') : '—'}
      {r.active.n > 0 && <small> · {num(r.active.n)}</small>}
    </span>
  )
}
function ranking(entries: Example[], back: boolean, onLocate: Locate) {
  return (
    <section className="wi-panel">
      <header>
        <h3>
          {back
            ? t('退回较多的物料', 'Most returns')
            : t('反复修改与耗时物料', 'Repeated edits and time spent')}
        </h3>
        <small>TOP 10</small>
      </header>
      {!entries.length ? (
        <p className="wi-note">
          {back
            ? t('暂无退回记录', 'No returns')
            : t('暂无重复修改或详情计时', 'No repeat saves or timed reviews')}
        </p>
      ) : (
        entries.map((row) => (
          <button
            key={row.warehouse + row.code}
            className="wi-example"
            onClick={() => onLocate(row.batch, row.version, row.code)}
          >
            <span>
              <b>{row.code}</b>
              <small>
                {row.name} · {row.warehouse}
              </small>
            </span>
            <span>
              {back
                ? num(row.returns) + t(' 次退回', ' returns')
                : row.edits
                  ? num(row.edits) + t(' 次额外修改', ' extra saves')
                  : detail(row)}
            </span>
            <ArrowUpRight size={15} />
          </button>
        ))
      )}
    </section>
  )
}

type PanelProps = {
  data: Analysis
  dimension: string
  setDimension: (d: string) => void
  choose: Choose
  onLocate: Locate
  path: string
  refresh: () => Promise<unknown>
}
export default function AnalysisPanel({
  data,
  dimension,
  setDimension,
  choose,
  onLocate,
  path,
  refresh,
}: PanelProps) {
  const [more, setMore] = useState(false)
  const [opened, setOpened] = useState('')
  if ('eligible' in data) return <ProductExperience data={data} choose={choose} />
  const { total: g, kind, groups } = data
  const materials = kind === 'materials',
    rules = kind === 'rules',
    cooperation = kind === 'collaboration',
    outcomes = kind === 'outcomes'
  const cells: Cell[] = materials
    ? [
        [t('提交物料行', 'Submitted lines'), num(g.lines), t('每版每行计一次', 'Once per round and line')],
        [
          t('单行有效用时', 'Active time per line'),
          g.active.n ? num(g.active.mean!) + ' ' + t('秒', 's') : '—',
          num(g.active.n) + t(' 行详情计时', ' timed lines'),
        ],
        metric(t('例外批准率', 'Exception rate'), g.exceptions, g.decided),
        metric(t('重复修改率', 'Repeat edits'), g.revised, g.decided),
      ]
    : rules
      ? [
          metric(t('建议采纳率', 'Suggestion uptake'), g.adopted, g.suggestions),
          metric(t('建议调整率', 'Adjusted quantity'), g.adjusted, g.suggestions),
          metric(t('提醒后改量', 'Adjusted after alert'), g.changed, g.alerted),
          metric(t('提醒后直接批准', 'First-save approval'), g.direct, g.alertDecisions),
        ]
      : cooperation
        ? [
            metric(t('首次提交通过率', 'First pass'), g.passed, g.first),
            [
              t('平均退回轮次', 'Returns per plan'),
              g.complete ? num((g.roundsBack || 0) / g.complete) : '—',
              num(g.complete) + t(' 份完整计划', ' complete plans'),
            ],
            metric(t('一次修改解决率', 'Resolved next round'), g.resolved, g.fixed),
            metric(t('同一问题再退回', 'Repeat reason'), g.same, g.comparable),
          ]
        : [
            metric(t('跟踪覆盖率', 'Coverage'), g.observed, g.lines),
            metric(t('数量满足率', 'Unit fill rate'), g.filled, g.demand),
            [
              t('观察期销量', 'Sales'),
              g.observed ? num(g.sales) : '—',
              num(g.days) + t(' 物料观察日', ' line-days'),
            ],
            [
              t('期末库存', 'Closing stock'),
              g.observed ? num(g.stock) : '—',
              num(g.observed) + t(' 条记录', ' observations'),
            ],
          ]
  const cols = materials
    ? [
        t('物料行', 'Lines'),
        t('有效用时 · 样本', 'Active · n'),
        t('退回率', 'Returned'),
        t('例外批准率', 'Exceptions'),
        t('重复修改率', 'Revised'),
      ]
    : rules
      ? [
          t('命中行', 'Hits'),
          t('例外批准率', 'Exceptions'),
          t('重复退回率', 'Repeat returns'),
          t('试算使用率', 'Trial use'),
          t('试算采纳率', 'Trial uptake'),
        ]
      : cooperation
        ? [
            t('已结首轮', 'First rounds'),
            t('首次通过率', 'First pass'),
            t('一次解决率', 'Resolved'),
            t('原样重提', 'Unchanged'),
            t('部分放行占比', 'Early release'),
          ]
        : [
            t('已跟踪 / 放行', 'Tracked / released'),
            t('销量', 'Sales'),
            t('期末库存', 'Stock'),
            t('需求量', 'Demand'),
            t('数量满足率', 'Fill rate'),
          ]
  function values(r: Totals) {
    return materials
      ? [
          num(r.lines),
          detail(r),
          bar(r.returns, r.ended),
          bar(r.exceptions, r.decided),
          bar(r.revised, r.decided),
        ]
      : rules
        ? [
            num(r.lines),
            bar(r.exceptions, r.decided),
            bar(r.repeated, r.rechecked),
            bar(r.trials, r.decided),
            bar(r.trialAdopted, r.trialPairs),
          ]
        : cooperation
          ? [
              num(r.first),
              bar(r.passed, r.first),
              bar(r.resolved, r.fixed),
              bar(r.unchanged, r.paired),
              bar(r.early, r.released),
            ]
          : [
              num(r.observed) + ' / ' + num(r.lines),
              ...[r.sales, r.stock, r.demand].map((n) => (r.observed ? num(n) : '—')),
              bar(r.filled, r.demand),
            ]
  }
  const subtitle = materials
    ? t('分类审核难度', 'Review effort')
    : rules
      ? t('规则命中与处理', 'Alerts and decisions')
      : cooperation
        ? t('各仓协作情况', 'Warehouse handoffs')
        : t('放行后的业务表现', 'After release')
  const hint = materials
    ? t(
        '有效用时按已计时的物料行汇总详情操作，剔除失焦和超过 30 秒的空闲。退回率按已结束版本计算，例外与重复保存按已有决定的行计算。',
        'Active time sums timed detail work per line. Returns use closed rounds. Exceptions and edits use decided lines.',
      )
    : rules
      ? t(
          '直接批准指有提醒、只保存一次即批准，含例外。以首次留存的海运建议和提交量比较。原建议与初始量相同的行不参与。调整指改量后仍与建议不同。重提时所有填写过的运输方式均与调整量一致，才计为采纳。',
          'First-save approval includes exceptions on flagged lines. Compare the first actionable sea suggestion with the submitted quantity. Trial uptake compares all revised modes with the next submission.',
        )
      : cooperation
        ? t(
            '只匹配所选范围内同一计划的连续版本。原样重提指海空运量和计划说明均未变化。同一问题按原因类别或意见原文相同识别。',
            'Consecutive rounds only. Unchanged means the same quantities and notes. Repeat reasons use the same category or exact note.',
          )
        : t(
            '按放行后的同仓同物料统计。满足率为满足总量除以需求总量。不同观察期仅作参考，无法单独证明审核决策的因果效果。',
            'Same warehouse and material after release. Fill rate uses total filled / total demand. Observations alone cannot establish causality.',
          )
  return (
    <div className="wi">
      {summary(cells)}
      <section className="wi-panel">
        <header>
          <h3>{subtitle}</h3>
          {!cooperation && (
            <select
              value={dimension}
              aria-label={t('分组方式', 'Group by')}
              onChange={(e) => setDimension(e.target.value)}
            >
              {dimensions.map((d) => (
                <option key={d} value={d}>
                  {d === 'signals' ? nameOf(d) : title(d)}
                </option>
              ))}
            </select>
          )}
        </header>
        {groups.length ? (
          <div className="wi-scroll">
            <table>
              <thead>
                <tr>
                  <th>
                    {cooperation
                      ? title('warehouse')
                      : dimension === 'signals'
                        ? nameOf(dimension)
                        : title(dimension)}
                  </th>
                  {cols.map((c) => (
                    <th key={c}>{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {groups.slice(0, more ? undefined : 10).map((r) => (
                  <Fragment key={r.key}>
                    <tr>
                      <th>
                        {r.evidence ? (
                          <button
                            className="wi-source"
                            aria-expanded={opened === r.key}
                            onClick={() => setOpened(opened === r.key ? '' : r.key)}
                          >
                            {groupLabel(dimension, r.key)}
                            <ChevronDown size={14} />
                          </button>
                        ) : (
                          groupLabel('warehouse', r.key)
                        )}
                      </th>
                      {values(r).map((v, i) => (
                        <td key={i}>{v}</td>
                      ))}
                    </tr>
                    {opened === r.key && r.evidence && (
                      <tr>
                        <td className="wi-drill" colSpan={cols.length + 1}>
                          <div className="wi-drill-heading">
                            <strong>{t('相关物料', 'Related materials')}</strong>
                            {rules ? (
                              <small>
                                {t('建议采纳', 'Uptake')} {fraction(r.adopted, r.suggestions)} ·{' '}
                                {t('提醒后直接批准', 'First-save approval')}{' '}
                                {fraction(r.direct, r.alertDecisions)}
                              </small>
                            ) : (
                              <small>
                                {t(
                                  '最多五行，优先显示退回和重复修改',
                                  'Up to five lines, returns and edits first',
                                )}
                              </small>
                            )}
                          </div>
                          {r.evidence.map((item, i) => (
                            <button
                              className="wi-example"
                              key={item.version + i}
                              onClick={() => onLocate(item.batch, item.version, item.code)}
                            >
                              <span>
                                <b>
                                  {item.code}　{item.name}
                                </b>
                                <small>
                                  {item.number} · V{item.seq}
                                </small>
                              </span>
                              <span>
                                {item.returned
                                  ? t('已退回', 'Returned')
                                  : item.status
                                    ? nameOf(item.status)
                                    : t('待复审', 'Pending')}
                              </span>
                              <ArrowUpRight size={15} />
                            </button>
                          ))}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="wi-blank">
            {outcomes
              ? t(
                  '所选范围尚无已放行物料。放行后可下载预填模板。',
                  'No released lines. Templates become available after release.',
                )
              : t('所选范围暂无提交记录', 'No submissions in this scope')}
          </p>
        )}
        {groups.length > 10 && (
          <button className="wi-link" onClick={() => setMore(!more)}>
            {more ? t('收起', 'Collapse') : t('展开全部', 'View all') + ' ' + num(groups.length)}
          </button>
        )}
        {!!g.lines && (
          <p className="wi-note">
            {!cooperation &&
              ['signals', 'tags'].includes(dimension) &&
              t('同一行可命中多组。', 'Groups can overlap. ')}
            {hint}
          </p>
        )}
      </section>
      {materials && !!g.lines && (
        <div className="wi-columns">
          {ranking(data.frequent, true, onLocate)}
          {ranking(data.hard, false, onLocate)}
        </div>
      )}
      {rules && !!g.lines && (
        <section className="wi-panel">
          <header>
            <h3>{t('人工干预与数据缺口', 'Intervention and gaps')}</h3>
          </header>
          {summary([
            metric(t('重复退回', 'Repeat returns'), g.repeated, g.rechecked),
            metric(t('保存过试算', 'Saved trials'), g.trials, g.decided),
            metric(t('重提采纳试算量', 'Trial uptake'), g.trialAdopted, g.trialPairs),
            metric(t('缺价格或体积', 'Missing price or volume'), g.missing, g.covered),
          ])}
          <p className="wi-note">
            {t(
              '主数据按留有价格和体积依据的 V4 行核对。没有原始建议、未结案或没有下一版的样本，不推算结果。',
              'Master data coverage uses recorded V4 inputs. Missing baselines or follow-ups are not estimated.',
            )}
          </p>
        </section>
      )}
      {cooperation && !!g.lines && (
        <div className="wi-columns">
          <section className="wi-panel">
            <header>
              <h3>{t('退回原因', 'Return reasons')}</h3>
              <small>TOP 10</small>
            </header>
            {!g.reasons.length && <p className="wi-note">{t('暂无退回记录', 'No returns')}</p>}
            {g.reasons.map(([reason, n]) => (
              <div className="wi-pair" key={reason}>
                <span>{reason === 'unspecified' ? title(reason) : reasonLabel(reason)}</span>
                <b>{num(n)}</b>
              </div>
            ))}
            <div className="wi-pair">
              <span>{t('退回意见填写率', 'Note coverage')}</span>
              <b>
                {ratio(g.notes, g.returns)} · {fraction(g.notes, g.returns)}
              </b>
            </div>
            <div className="wi-pair">
              <span>{t('仅补充说明', 'Notes only')}</span>
              <b>
                {ratio(g.explanationOnly, g.paired)} · {fraction(g.explanationOnly, g.paired)}
              </b>
            </div>
          </section>
          <section className="wi-panel">
            <header>
              <h3>{t('部分放行', 'Partial release')}</h3>
            </header>
            <div className="wi-pair">
              <span>{t('提前放行占比', 'Share released early')}</span>
              <b>
                {ratio(g.early, g.released)} · {fraction(g.early, g.released)}
              </b>
            </div>
            <div className="wi-pair">
              <span>{t('平均提前', 'Mean lead time')}</span>
              <b>{duration(g.lead.mean)}</b>
            </div>
            <div className="wi-pair">
              <span>{t('累计少等', 'Cumulative lead')}</span>
              <b>{g.lead.n ? num(g.hours) + t(' 行小时', ' line-hours') : '—'}</b>
            </div>
            <p className="wi-note">
              {t('从部分放行到整单结案逐行计算。可配对', 'From partial release to closure. Matched ')}{' '}
              {num(g.lead.n)} / {num(g.early)} {t('行。', 'lines.')}
            </p>
          </section>
        </div>
      )}
      {outcomes && <ReleaseFollowUp path={path} available={!!g.lines} refresh={refresh} />}
    </div>
  )
}
