import { MotionGroup } from './MotionGroup'
import { useState } from 'react'
import { tr as t } from './i18n'
import { fraction, num, ratio, title, type Activity, type Lens, type Product } from './insightFields'

function average(n: number, d: number, unit = '') {
  return d ? num((n || 0) / d) + unit : '—'
}
const seconds = (n: number, d: number) => average(n / 1000, d, t(' 秒', ' s'))
function row(name: string, value: string, note = '') {
  return (
    <div className="wi-pair" key={name}>
      <span>{name}</span>
      <span>
        <b>{value}</b>
        {note && <small>{note}</small>}
      </span>
    </div>
  )
}
function comparison(a: Activity, b: Activity) {
  const measures = [
    [t('每百行有效用时（分钟）', 'Active min / 100 lines'), 'active_ms', 'lines', 1 / 600],
    [t('每版操作次数', 'Actions per round'), 'actions', 'rounds', 1],
    [t('每版打开详情', 'Detail opens per round'), 'details', 'rounds', 1],
    [t('保存失败率', 'Save failures'), 'failed', 'saves', 100],
    [t('重复修改率', 'Repeated edits'), 'revised', 'decided', 100],
    [t('平均保存响应（毫秒）', 'Mean save latency (ms)'), 'response_ms', 'saves', 1],
  ] as const
  return (
    <div className="wi-scroll">
      <table>
        <thead>
          <tr>
            {[
              t('已结束的复审', 'Finished reviews'),
              t('基准版本', 'Baseline'),
              t('对比版本', 'Comparison'),
              t('相对变化', 'Relative change'),
            ].map((s) => (
              <th key={s}>{s}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {measures.map(([name, k, base, m]) => {
            const metric = (c: Activity) => (c[base] ? ((c[k] || 0) * m) / c[base] : null)
            const before = metric(a),
              after = metric(b)
            const delta = before && after !== null ? ((after - before) * 100) / before : null
            const display = (n: number | null) => (n === null ? '—' : num(n) + (m === 100 ? '%' : ''))
            return (
              <tr key={k}>
                <th>{name}</th>
                <td title={fraction(a[k], a[base])}>{display(before)}</td>
                <td title={fraction(b[k], b[base])}>{display(after)}</td>
                <td>{delta === null ? '—' : (delta > 0 ? '+' : '') + num(delta) + '%'}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
export default function ProductExperience({ data, choose }: { data: Product; choose: (k: Lens) => void }) {
  const [before, setBefore] = useState(''),
    [after, setAfter] = useState('')
  const { groups, total, imports } = data
  const a = groups.find((g) => g.key === before) ?? groups.at(-2)
  const b = groups.find((g) => g.key === after && g !== a) ?? [...groups].reverse().find((g) => g !== a)
  const c = total.usage,
    f = total.complete
  const comparing = data.kind === 'versions'
  const coverage = fraction(total.versions, data.eligible)
  return (
    <div className="wi">
      <div className="wi-switcher">
        <MotionGroup className="work-switch">
          <button aria-pressed={!comparing} onClick={() => choose('experience')}>
            {t('操作体验', 'Interactions')}
          </button>
          <button aria-pressed={comparing} onClick={() => choose('versions')}>
            {title('versions')}
          </button>
        </MotionGroup>
        <small>
          {t('有记录的复审版本', 'Instrumented rounds')} · {coverage}
        </small>
      </div>
      {comparing ? (
        <section className="wi-panel">
          <header>
            <h3>{t('界面版本对比', 'Compare UI builds')}</h3>
            <small>
              {t('排除跨版本复审', 'Mixed builds excluded')} · {num(data.mixed)}
            </small>
          </header>
          {groups.length >= 2 && a && b ? (
            <>
              <div className="wi-compare">
                {[a, b].map((build, i) => (
                  <label key={i}>
                    {i ? t('对比版本', 'Comparison') : t('基准版本', 'Baseline')}
                    <select
                      value={build.key}
                      onChange={(e) => (i ? setAfter(e.target.value) : setBefore(e.target.value))}
                    >
                      {groups.map((g) => (
                        <option key={g.key} value={g.key} disabled={g === (i ? a : b)}>
                          UI {g.key}
                        </option>
                      ))}
                    </select>
                    <small>
                      {num(build.complete.rounds)} {t('个已计时版本', 'timed rounds')} ·{' '}
                      {num(build.complete.lines)} {t('行', 'lines')}
                    </small>
                  </label>
                ))}
                <button
                  className="wi-link"
                  onClick={() => {
                    setAfter(a.key)
                    setBefore(b.key)
                  }}
                >
                  {t('交换', 'Swap')}
                </button>
              </div>
              {comparison(a.complete, b.complete)}
            </>
          ) : (
            <p className="wi-blank">
              {groups.length ? 'UI ' + groups[0].key + ' · ' : ''}
              {t('需要两个有记录的界面版本才能对比。', 'Two measured UI builds are required.')}
            </p>
          )}
          <p className="wi-note">
            {t(
              '只比较从零行已审开始计时、且留有结束记录的版本。可按仓库、行数、物料类别和审核标准缩小范围。基准为零时不计算相对变化。',
              'Only rounds timed from zero decisions to completion. Match warehouse, size, material and standard first. No relative change for zero baselines.',
            )}
          </p>
        </section>
      ) : (
        <>
          {!total.versions ? (
            <section className="wi-panel">
              <header>
                <h3>{t('复审操作', 'Review interactions')}</h3>
              </header>
              <p className="wi-blank">
                {t(
                  '所选范围暂无操作样本。新复审从 UI 73 开始记录。',
                  'No samples. Measurement started in UI 73.',
                )}
              </p>
            </section>
          ) : (
            <>
              <div className="wi-summary">
                {[
                  [
                    t('每百行有效用时', 'Active / 100 lines'),
                    average(f.active_ms / 600, f.lines, t(' 分', ' min')),
                    num(f.lines) + t(' 行', ' lines'),
                  ],
                  [
                    t('每版操作次数', 'Actions per round'),
                    average(f.actions, f.rounds),
                    num(f.rounds) + t(' 版已结束', ' completed rounds'),
                  ],
                  [t('保存失败率', 'Save failures'), ratio(c.failed, c.saves), fraction(c.failed, c.saves)],
                  [
                    t('平均保存响应', 'Mean save latency'),
                    average(c.response_ms, c.saves, ' ms'),
                    num(c.saves) + t(' 次保存', ' saves'),
                  ],
                ].map(([k, v, m]) => (
                  <div key={k}>
                    <span>{k}</span>
                    <strong>{v}</strong>
                    <small>{m}</small>
                  </div>
                ))}
              </div>
              <div className="wi-columns">
                <section className="wi-panel">
                  <header>
                    <h3>{t('操作路径', 'Review workflow')}</h3>
                    <small>
                      {num(c.sessions)} {t('次访问', 'visits')}
                    </small>
                  </header>
                  {row(
                    t('打开详情 / 重复打开', 'Details / reopens'),
                    num(c.details) + ' / ' + num(c.reopens),
                  )}
                  {row(
                    t('重复修改行 / 额外保存', 'Revised lines / extra saves'),
                    num(c.revised) + ' / ' + num(c.extra),
                  )}
                  {row(t('试算次数', 'Trial calculations'), num(c.trials))}
                  {row(t('撤销 / 重做', 'Undo / redo'), num(c.undo) + ' / ' + num(c.redo))}
                  {row(
                    t('无结果搜索', 'Empty searches'),
                    ratio(c.empty, c.searches),
                    fraction(c.empty, c.searches),
                  )}
                  {row(
                    t('切换筛选 / 切回旧条件', 'Filter changes / revisits'),
                    num(c.switches) + ' / ' + num(c.revisits),
                  )}
                  {row(
                    t('每次访问横向滚动', 'Horizontal scroll per visit'),
                    average(c.scroll, c.sessions, ' px'),
                  )}
                </section>
                <section className="wi-panel">
                  <header>
                    <h3>{t('使用习惯与耗时', 'Usage and timing')}</h3>
                  </header>
                  {row(
                    t('专注模式使用率', 'Focus mode'),
                    ratio(c.focused, c.sessions),
                    fraction(c.focused, c.sessions),
                  )}
                  {row(
                    t('快捷键使用率', 'Shortcut use'),
                    ratio(c.keyboard, c.sessions),
                    fraction(c.keyboard, c.sessions),
                  )}
                  {row(
                    t('结束前离开', 'Left before completion'),
                    ratio(c.exit, c.ended),
                    fraction(c.exit, c.ended),
                  )}
                  {row(
                    t('批量确认 · 折算单行', 'Bulk dialog per row'),
                    seconds(c.bulk_ms, c.bulk_rows),
                    num(c.bulk_rows) + t(' 行', ' lines'),
                  )}
                  {row(
                    t('快捷操作 · 单行', 'Quick control per row'),
                    seconds(c.quick_ms, c.quick_rows),
                    num(c.quick_rows) + t(' 行', ' lines'),
                  )}
                  <p className="wi-note">
                    {t(
                      '按复审访问统计。批量从打开确认框计时，快捷操作从按钮获得焦点或指针移入计时。离开可能是正常暂停。',
                      'Bulk starts on dialog open, quick actions on focus or pointer entry. Exits can be normal breaks.',
                    )}
                  </p>
                </section>
              </div>
            </>
          )}
          <section className="wi-panel">
            <header>
              <h3>{t('导入异常', 'Import failures')}</h3>
              <small>
                {imports.files
                  ? fraction(imports.blocked, imports.files) + t(' 份文件', ' files')
                  : t('暂无导入记录', 'No imports')}
              </small>
            </header>
            {imports.reasons.map(([k, n]) =>
              row(
                k === 'material'
                  ? t('物料数据', 'Material data')
                  : k === 'other'
                    ? t('其他原因', 'Other')
                    : title(k),
                num(n),
                ratio(n, imports.blocked),
              ),
            )}
            <p className="wi-note">
              {t(
                '按任务创建日与仓库统计。处理失败或校验阻断的文件按首个原因计一次。',
                'By job date and warehouse. Failed or blocked files count once by first issue.',
              )}
            </p>
          </section>
        </>
      )}
      <p className="wi-note">
        {t(
          '复审按提交日期归组，访问汇总保留 30 天。每百行统计前台活动时间，排除保存等待、失焦及超过 30 秒的空闲。物料筛选保留命中的整版。',
          'By submission date. Visits retained for 30 days. Active time excludes saves, blur and idle beyond 30s. Filters include whole matching rounds.',
        )}
      </p>
    </div>
  )
}
