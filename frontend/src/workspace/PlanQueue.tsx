import {
  ArrowRight,
  ArrowUpRight,
  CalendarRange,
  RotateCcw,
  Warehouse as WarehouseIcon,
  ChartColumn,
  CheckCircle2,
  ChevronDown,
  ClipboardCheck,
  History,
  Layers3,
  Plus,
} from 'lucide-react'
import { Fragment, useEffect, useMemo, useRef } from 'react'
import { date, planStateLabel } from '../api'
import type { Notify } from '../ActionFeedback'
import { usePlannerApproval } from '../plan/usePlannerApproval'
import { systemText, tr, useLanguage, warehouseName } from '../i18n'
import { NotificationPreview, type InboxItem, type InboxPage } from '../NotificationCenter'
import { periodLabel } from '../periods'
import type { PlanDestination } from '../plan/workflow'
import PlanOverview from '../PlanOverview'
import RefreshButton, { type RefreshResult } from '../RefreshButton'
import SearchField from '../SearchField'
import QueueViews from './QueueViews'
import { Badge, Empty } from '../ui'
import WarehouseLabel, { WarehouseSelect } from '../WarehouseLabel'
import { StageTime } from '../Workflow'
import ActionDesk from './ActionDesk'
import UpdateDates from './UpdateDates'
import { collectQueue, type QueueContext } from './queue'
import type { Warehouse } from './types'
import MaterialLookup from './MaterialLookup'
import type { useQueueFilters } from './useQueueFilters'

type Props = Omit<QueueContext, 'filters'> & {
  queue: ReturnType<typeof useQueueFilters>
  notify: Notify
  showApproval: boolean
  warehouses: Warehouse[]
  refresh: boolean
  load: (wait: boolean) => Promise<RefreshResult>
  inboxPreview: InboxPage | null
  openNote: (note: InboxItem) => Promise<void>
  nav: (view: string, filter?: string, keep?: boolean) => void
  openBatch: (id: string, confirmed?: boolean, destination?: PlanDestination | null) => boolean
  preparePlanView: () => void
  onNew: () => void
  plansLabel: string
}
export default function PlanQueue({
  queue,
  notify,
  showApproval,
  warehouses,
  batches,
  user,
  reviewer,
  planner,
  view,
  refresh,
  load,
  inboxPreview,
  openNote,
  nav,
  openBatch,
  preparePlanView,
  onNew,
  plansLabel,
}: Props) {
  const { filters, change, clearScope, clearFilters } = queue
  const { scopeWarehouse, scopePeriod, fromDay, toDay, search, state } = filters
  const language = useLanguage()
  const {
    periods,
    taskCount,
    returnedCount,
    closed,
    planUnit,
    hasWorkQueue,
    homeStates,
    closedFilters,
    awaitingWarehouse,
    listFilterActive,
    visible,
    previewId,
    canReview,
    canEdit,
    finalReady,
  } = useMemo(
    () => collectQueue({ filters, user, view, planner, reviewer, batches }),
    [filters, user, view, planner, reviewer, batches, language],
  )
  const showResults = showApproval && planner && view !== 'history' && !refresh
  usePlannerApproval(user.id, showResults ? visible : null, notify)

  // The inbox also refreshes when returning to a tab. Re-read a stale queue once per result.
  const requestedResult = useRef<string | null>(null)
  useEffect(() => {
    if (!showResults) return
    const result = inboxPreview?.items.find(
      (note) =>
        note.kind === 'FINALIZED' &&
        note.state === 'APPROVED' &&
        batches.some(
          (b) => b.owner === user.id && b.current_id === note.version_id && b.state !== 'APPROVED',
        ),
    )
    if (result && requestedResult.current !== result.id) {
      requestedResult.current = result.id
      void load(false)
    }
  }, [showResults, inboxPreview, user.id, batches, load])
  return (
    <>
      <div className="page-heading">
        <div>
          <h1 key={view}>
            {view === 'history'
              ? systemText('历史记录')
              : view === 'plans'
                ? plansLabel
                : systemText('计划工作台')}
          </h1>
        </div>
        <div className="actions">
          {view === 'home' && (
            <ActionDesk
              rows={visible}
              review={canReview}
              edit={canEdit}
              final={finalReady}
              open={openBatch}
            />
          )}
          <RefreshButton
            key={view}
            label={systemText('刷新计划')}
            pending={refresh}
            onRefresh={() => load(true)}
          />
          {planner && (
            <button
              data-usage-target="create"
              className="primary"
              disabled={!warehouses.length}
              onClick={onNew}
            >
              <Plus size={17} />
              {systemText('新建计划')}
            </button>
          )}
        </div>
      </div>
      <div className="scope-controls">
        <div className="scope-choice" data-active={!!scopeWarehouse || undefined}>
          {!scopeWarehouse && <WarehouseIcon size={16} />}
          <WarehouseSelect
            aria-label={systemText('统计仓库')}
            value={scopeWarehouse}
            onChange={(e) => change({ scopeWarehouse: e.target.value, scopePeriod: '' })}
          >
            <option value="" title={systemText('全部授权仓库')}>
              {tr('全部授权仓库', 'All warehouses')}
            </option>
            {warehouses.map((w) => (
              <option key={w.code} value={w.code}>
                {warehouseName(w.name)}
              </option>
            ))}
          </WarehouseSelect>
          <ChevronDown size={14} />
        </div>
        {view !== 'home' && (
          <div className="scope-choice" data-active={!!scopePeriod || undefined}>
            <CalendarRange size={16} />
            <select
              aria-label={systemText('筛选计划周期')}
              value={scopePeriod}
              onChange={(e) => change({ scopePeriod: e.target.value })}
            >
              <option value="">{systemText('全部周期')}</option>
              {periods.map(([value, period]) => (
                <option key={value} value={value}>
                  {period.label}
                </option>
              ))}
            </select>
            <ChevronDown size={14} />
          </div>
        )}
        <UpdateDates key={view} fromDay={fromDay} toDay={toDay} onApply={change} />
        {(scopeWarehouse || fromDay || toDay || scopePeriod) && (
          <button
            className="scope-reset"
            title={systemText('重置范围')}
            aria-label={systemText('重置范围')}
            onClick={clearScope}
          >
            <RotateCcw size={15} />
            <span>{tr('重置', 'Reset')}</span>
          </button>
        )}
      </div>
      {view === 'home' && (
        <div className="stats-strip">
          <button onClick={() => nav('plans', reviewer || planner ? 'pending' : 'active', true)}>
            <span className="stat-icon rose">
              <ClipboardCheck size={21} />
            </span>
            <div>
              <small>
                {reviewer && !planner
                  ? systemText('等待复审')
                  : reviewer || planner
                    ? systemText('待我处理')
                    : systemText('进行中')}
              </small>
              <strong>
                {taskCount}
                <em>{planUnit(taskCount)}</em>
              </strong>
            </div>
            <ArrowUpRight size={16} />
          </button>
          <button onClick={() => nav('plans', 'RETURNED', true)}>
            <span className="stat-icon coral">
              <History size={21} />
            </span>
            <div>
              <small>{systemText('退回修改')}</small>
              <strong>
                {returnedCount}
                <em>{planUnit(returnedCount)}</em>
              </strong>
            </div>
            <ArrowUpRight size={16} />
          </button>
          <button onClick={() => nav('history', 'completed', true)}>
            <span className="stat-icon teal">
              <CheckCircle2 size={21} />
            </span>
            <div>
              <small>{systemText('已完成审核')}</small>
              <strong>
                {closed.length}
                <em>{planUnit(closed.length)}</em>
              </strong>
            </div>
            <ArrowUpRight size={16} />
          </button>
          <div>
            <span className="stat-icon blue">
              <Layers3 size={21} />
            </span>
            <div>
              <small>{systemText('授权仓库')}</small>
              <strong>
                {warehouses.length}
                <em>{tr('个仓库', warehouses.length === 1 ? 'warehouse' : 'warehouses')}</em>
              </strong>
            </div>
          </div>
        </div>
      )}
      <div className={view === 'home' ? 'workspace-grid' : ''}>
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h2>
                {view === 'home'
                  ? hasWorkQueue
                    ? systemText('我的待处理')
                    : systemText('当前计划')
                  : view === 'history'
                    ? systemText('审核档案')
                    : systemText('计划列表')}
              </h2>
              <span>
                {visible.length} {planUnit(visible.length)}
              </span>
            </div>
            {view !== 'home' && (
              <MaterialLookup
                rows={visible}
                show={(b, code) => openBatch(b.id, false, { section: 'material', round: b.current_id, code })}
              />
            )}
            {view === 'home' && (
              <button className="text-button" onClick={() => nav('plans', 'all', true)}>
                {systemText('全部计划')}
                <ArrowRight size={14} />
              </button>
            )}
          </div>
          <div className="list-toolbar">
            <QueueViews
              key={user.id + view}
              id={user.id}
              view={view}
              filters={filters}
              apply={change}
              warehouses={warehouses.map((w) => w.code)}
            />
            <SearchField
              label={systemText('搜索计划名称、编号或仓库')}
              value={search}
              onChange={(search) => change({ search })}
            />
            <div className="scope-choice queue-status" data-active={state !== 'all' || undefined}>
              <select
                aria-label={systemText('筛选计划状态')}
                value={state}
                onChange={(e) => change({ state: e.target.value })}
              >
                <option value="all">{systemText('全部状态')}</option>
                {view === 'plans' && hasWorkQueue && (
                  <option value="pending">{systemText('待我处理')}</option>
                )}
                {view === 'plans' && <option value="active">{systemText('进行中')}</option>}
                {view === 'history' && <option value="completed">{systemText('已完成审核')}</option>}
                {(view === 'plans' || (view === 'home' && homeStates.includes('IN_REVIEW'))) && (
                  <option value="awaitingFinal">{tr('待终审', 'Awaiting final review')}</option>
                )}
                {(view === 'history'
                  ? [...closedFilters, 'VOID']
                  : view === 'home'
                    ? homeStates
                    : ['DRAFT', 'SUBMITTED', 'IN_REVIEW', 'RETURNED', ...closedFilters, 'VOID']
                ).map((s) => (
                  <option key={s} value={s}>
                    {planStateLabel(s)}
                  </option>
                ))}
              </select>
              <ChevronDown size={14} />
            </div>
          </div>
          {visible.length ? (
            <div className="table-scroll plan-queue-scroll">
              <table className="batch-table">
                <thead>
                  <tr>
                    <th>{systemText('计划 / 仓库')}</th>
                    <th>{systemText('状态')}</th>
                    <th>{reviewer && view !== 'history' ? systemText('未复审') : systemText('计划行')}</th>
                    <th>{systemText('需关注')}</th>
                    <th>{systemText('更新时间')}</th>
                    <th />
                  </tr>
                </thead>
                <tbody className="queue-rows">
                  {visible.map((b) => {
                    const expanded = b.id === previewId
                    return (
                      <Fragment key={b.id}>
                        <tr className={expanded ? 'overview-selected' : undefined}>
                          <td>
                            <button
                              id={'plan-title-' + b.id}
                              className="row-link"
                              onPointerEnter={preparePlanView}
                              onFocus={preparePlanView}
                              onClick={() => openBatch(b.id)}
                            >
                              {b.title}
                            </button>
                            <small>
                              <WarehouseLabel code={b.warehouse} name={b.warehouse_name} /> <span>·</span>{' '}
                              {b.number} <span>·</span> {periodLabel(b.period, b.period_info?.label)} · V
                              {b.version}
                            </small>
                            {b.has_release && <small>{tr('已有放行记录', 'Released lines available')}</small>}
                          </td>
                          <td>
                            <Badge
                              value={b.state}
                              label={
                                b.state === 'SUBMITTED'
                                  ? systemText('待领取')
                                  : finalReady(b)
                                    ? tr('待终审', 'Awaiting final review')
                                    : planStateLabel(b.state)
                              }
                            />
                            {b.reviewer_name && <small>{b.reviewer_name}</small>}
                            {b.state === 'IN_REVIEW' && !b.reviewer_id && (
                              <small>{systemText('待领取')}</small>
                            )}
                          </td>
                          <td
                            className="mono"
                            data-label={systemText(reviewer && view !== 'history' ? '未复审' : '计划行')}
                          >
                            {reviewer && view !== 'history'
                              ? ['SUBMITTED', 'IN_REVIEW'].includes(b.state)
                                ? Math.max(0, b.summary.total - b.summary.reviewed)
                                : '—'
                              : b.summary.total}
                          </td>
                          <td data-label={systemText('需关注')}>
                            <span className={b.summary.attention ? 'attention-count mono' : 'mono'}>
                              {b.summary.attention}
                            </span>
                          </td>
                          <td className="muted">
                            {date(b.updated_at)}
                            <StageTime
                              state={finalReady(b) ? 'FINAL_REVIEW' : b.state}
                              seconds={b.stage_seconds}
                              queue={b.queue_seconds}
                            />
                          </td>
                          <td>
                            <div className="plan-queue-actions">
                              <button
                                type="button"
                                className="plan-preview-toggle"
                                id={'preview-toggle-' + b.id}
                                aria-expanded={expanded}
                                aria-controls={expanded ? 'overview-' + b.id : undefined}
                                aria-label={tr('计划概览，', 'Plan overview, ') + b.title}
                                onClick={() => change({ chosenPreview: expanded ? null : b.id })}
                              >
                                <ChartColumn size={14} />
                                {tr('概览', 'Overview')}
                                <ChevronDown size={12} />
                              </button>
                              <button
                                id={'plan-action-' + b.id}
                                className="text-button queue-open"
                                onPointerEnter={preparePlanView}
                                onFocus={preparePlanView}
                                onClick={() => openBatch(b.id)}
                              >
                                {canReview(b)
                                  ? !b.reviewer_id
                                    ? systemText('查看并领取')
                                    : b.summary.reviewed === b.summary.total
                                      ? tr('核对终审', 'Finalize review')
                                      : systemText('继续复审')
                                  : canEdit(b)
                                    ? b.state === 'RETURNED'
                                      ? tr('修改退回行', 'Revise lines')
                                      : systemText('继续编辑')
                                    : b.has_release
                                      ? tr('查看备料', 'View release')
                                      : systemText('查看')}
                                <ArrowRight size={14} />
                              </button>
                            </div>
                          </td>
                        </tr>
                        {expanded && (
                          <tr className="batch-overview-row">
                            <td colSpan={6} id={'overview-' + b.id}>
                              <PlanOverview
                                key={b.current_id}
                                version={b.current_id}
                                round={b.version}
                                revision={b.revision}
                                state={b.state}
                                onLocate={(row) =>
                                  openBatch(b.id, false, {
                                    section: 'material',
                                    round: row.version_id,
                                    code: row.code,
                                  })
                                }
                              />
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    )
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty
              title={
                awaitingWarehouse
                  ? tr('尚未分配仓库', 'No warehouse assigned yet')
                  : listFilterActive
                    ? systemText('没有符合条件的计划')
                    : view === 'history'
                      ? systemText('暂无审核档案')
                      : view === 'home' && hasWorkQueue
                        ? systemText('暂无待处理计划')
                        : systemText('暂无计划')
              }
            >
              {awaitingWarehouse ? (
                <span>
                  {tr('请联系管理员分配仓库权限。', 'Ask your administrator to assign you a warehouse.')}
                </span>
              ) : listFilterActive ? (
                <button className="text-button" onClick={clearFilters}>
                  {systemText('清除筛选')}
                </button>
              ) : (
                planner &&
                view !== 'history' && (
                  <button
                    data-usage-target="create"
                    className="secondary"
                    disabled={!warehouses.length}
                    onClick={onNew}
                  >
                    <Plus size={16} />
                    {systemText('新建计划')}
                  </button>
                )
              )}
            </Empty>
          )}
        </section>
        {view === 'home' && (
          <NotificationPreview data={inboxPreview} onOpen={openNote} onAll={() => nav('inbox')} />
        )}
      </div>
    </>
  )
}
