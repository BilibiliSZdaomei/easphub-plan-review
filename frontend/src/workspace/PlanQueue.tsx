import {
  ArrowRight,
  CalendarRange,
  ListChecks,
  RotateCcw,
  Warehouse as WarehouseIcon,
  ChartColumn,
  ChevronDown,
  Plus,
  ShoppingCart,
  Trash2,
  UserRound,
} from 'lucide-react'
import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { date, planStateLabel } from '../api'
import type { Notify } from '../ActionFeedback'
import { usePlannerApproval } from '../plan/usePlannerApproval'
import { systemText, tr, useLanguage } from '../i18n'
import type { InboxPage } from '../NotificationCenter'
import './home.css'
import { MotionGroup } from '../MotionGroup'
import PageNavigator from '../PageNavigator'
import { DeletePlanButton, PlanBin, PlanConfirmation } from './PlanBin'
import { usePlanVisibility } from '../plan/usePlanVisibility'
import { RenameButton, RenamePlan } from './RenamePlan'
import OrderDesk, { OrderLink } from '../orders/OrderDesk'

import { PlannerMetric } from './PlannerMetric'
import { periodLabel } from '../periods'
import type { PlanDestination } from '../plan/workflow'
import FileJobs from '../FileJobs'
import PlanOverview from '../PlanOverview'
import RefreshButton, { type RefreshResult } from '../RefreshButton'
import SearchField from '../SearchField'
import { Badge, Empty } from '../ui'
import WarehouseLabel, { WarehouseOption, WarehouseSelect } from '../WarehouseLabel'
import { StageTime } from '../Workflow'
import UpdateDates from './UpdateDates'
import { collectQueue, type QueueContext } from './queue'
import type { BatchSummary, Warehouse } from './types'
import type { useQueueFilters } from './useQueueFilters'

type Props = Omit<QueueContext, 'filters'> & {
  queue: ReturnType<typeof useQueueFilters>
  notify: Notify
  showApproval: boolean
  warehouses: Warehouse[]
  refresh: boolean
  load: (wait: boolean) => Promise<RefreshResult>
  inboxPreview: InboxPage | null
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
  pageData,
  user,
  reviewer,
  planner,
  view,
  refresh,
  load,
  inboxPreview,
  openBatch,
  preparePlanView,
  onNew,
  plansLabel,
}: Props) {
  const { filters, change, clearScope, clearFilters } = queue
  const [files, setFiles] = useState(false)
  const [bin, setBin] = useState<'manage' | 'trash' | null>(null)
  const [renaming, setRenaming] = useState<BatchSummary | null>(null)
  const [ordering, setOrdering] = useState<string | null>(null)
  const due = pageData?.due||0
  const [removing, setRemoving] = useState<BatchSummary | null>(null)
  const activePlan = renaming || removing
  usePlanVisibility(activePlan ? [activePlan.id] : [], () => {
    setRenaming(null)
    setRemoving(null)
    void load(true)
  })
  const toolbar = useRef<HTMLDivElement>(null)
  const admin = user.roles.includes('ADMIN')
  const { category, scopeOwner, scopeWarehouse, scopePeriod, fromDay, toDay, search, state } = filters
  const language = useLanguage()
  const {
    periods,
    people,
    categories,
    pagination,
    planUnit,
    hasWorkQueue,
    closedFilters,
    awaitingWarehouse,
    listFilterActive,
    total,
    previewId,
    canReview,
    canEdit,
    finalReady,
  } = useMemo(
    () => collectQueue({ filters, user, view, planner, reviewer, batches, pageData }),
    [filters, user, view, planner, reviewer, batches, pageData, language],
  )
  const showResults = showApproval && !files && !bin && !renaming && ordering === null && !removing && planner && view !== 'history' && !refresh
  usePlannerApproval(user.id, showResults ? pagination.rows : null, notify)

  // The inbox also refreshes when returning to a tab. Re-read a stale queue once per result.
  const requestedResult = useRef<string | null>(null)
  useEffect(() => {
    if (!showResults) return
    const result = inboxPreview?.items.find(
      (note) =>
        (note.kind === 'FINALIZED' || note.kind === 'RETURNED') &&
        batches.some(b => b.owner === user.id && b.id === note.batch_id &&
          ((note.current_seq ?? 0) > b.version ||
           (note.kind === 'FINALIZED' && note.state === 'APPROVED' &&
            b.current_id === note.version_id && b.state !== 'APPROVED'))),
    )
    if (result && requestedResult.current !== result.id) {
      requestedResult.current = result.id
      void load(false)
    }
  }, [showResults, inboxPreview, user.id, batches, load])
  const home = view === 'home'
  const scope = (
    <div className="scope-controls">
      <div className="scope-choice" data-active={!!scopeWarehouse || undefined}>
        {!scopeWarehouse && <WarehouseIcon size={16} />}
        <WarehouseSelect
          className="warehouse-picker"
          aria-label={systemText('统计仓库')}
          value={scopeWarehouse}
          onChange={(e) => change({ scopeWarehouse: e.target.value, scopePeriod: '' })}
        >
          <option value="" title={systemText('全部授权仓库')}>
            {tr('全部授权仓库', 'All warehouses')}
            {home ? ' · ' + warehouses.length : ''}
          </option>
          {warehouses.map((w) => (
            <WarehouseOption key={w.code} warehouse={w} />
          ))}
        </WarehouseSelect>
        <ChevronDown size={14} />
      </div>
      <div className="scope-choice" data-active={!!scopePeriod || undefined}>
        <CalendarRange size={16} />
        <select
          aria-label={systemText('筛选计划周期')}
          value={scopePeriod}
          onChange={(e) => change({ scopePeriod: e.target.value })}
        >
          <option value="">{systemText('全部周期')}</option>
          {scopePeriod && !periods.some(([id]) => id === scopePeriod) &&
            <option value={scopePeriod}>{periodLabel(scopePeriod)}</option>}
          {periods.map(([value, period]) => (
            <option key={value} value={value}>
              {period.label}
            </option>
          ))}
        </select>
        <ChevronDown size={14} />
      </div>
      <UpdateDates key={view} fromDay={fromDay} toDay={toDay} onApply={change} />
      {(scopeWarehouse || scopeOwner || fromDay || toDay || scopePeriod) && (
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
  )
  const homeLabel = tr('计划工作台', 'Plan workspace')
  const totals = home && (
    <MotionGroup role="navigation" className="stats-strip" aria-label={tr('计划分类', 'Plan categories')}>
      {categories.map(({ id, label, count }) => (
        <button type="button" key={id} aria-pressed={category === id} onClick={() => change({ category: id })}>
          <span>{label}</span>
          <strong>{count}</strong>
        </button>
      ))}
    </MotionGroup>
  )
  function changePage(page: number) {
    change({ page })
    toolbar.current?.scrollIntoView({ block: 'start' })
  }
  return (
    <>
      <div className={home ? 'page-heading home-heading' : 'page-heading'}>
        <div>
          <h1 key={view}>
            {view === 'history'
              ? systemText('历史记录')
              : view === 'plans'
                ? plansLabel
                : systemText('计划工作台')}
          </h1>
        </div>
        {home && scope}
        <div className="actions">
          <button className="secondary" onClick={() => setFiles(true)}>{tr('文件任务','File tasks')}</button>
          {(planner || admin) && (
            <button className="secondary order-open" onClick={() => setOrdering('')}
              title={tr('全部可见计划 · 待下单行数', 'Pending lines across all visible plans')}>
              <ShoppingCart size={16} />{tr('待下单', 'To order')}{due > 0 && <b>{due}</b>}
            </button>
          )}
          {admin && (
            <button className="secondary plan-bin-open" onClick={() => setBin('manage')}>
              <ListChecks size={16} />{tr('管理全部计划', 'Manage all plans')}
            </button>
          )}
          {planner && (
            <button className="secondary plan-bin-open" onClick={() => setBin('trash')}>
              <Trash2 size={15} />{tr('回收站', 'Recycle bin')}
            </button>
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
      {!home && scope}
      <div className={home ? 'home-queue' : ''}>
        <section className="panel" aria-label={home ? homeLabel : undefined}>
          {!home && (
            <div className="panel-heading">
              <div>
                <h2>{view === 'history' ? systemText('审核档案') : systemText('计划列表')}</h2>
                <span>
                  {total} {planUnit(total)}
                </span>
              </div>
            </div>
          )}
          <div className="list-toolbar" ref={toolbar}>
            {totals}
            {(people.length > 1 || scopeOwner) && (
              <div className="scope-choice queue-status queue-owner" data-active={!!scopeOwner || undefined}>
                <UserRound size={15} />
                <select aria-label={tr('筛选计划员', 'Filter by planner')} value={scopeOwner}
                  onChange={(e) => change({ scopeOwner: e.target.value })}>
                  <option value="">{tr('全部计划员', 'All planners')}</option>
                  {scopeOwner && !people.some(([id]) => id === scopeOwner) &&
                    <option value={scopeOwner}>{tr('原计划员', 'Previous planner')}</option>}
                  {people.map(([id, name]) => (
                    <option key={id} value={id}>{id === user.id ? tr('我的计划', 'My plans') : name}</option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>
            )}
            <SearchField
              label={tr('搜名称、编号、仓库或姓名', 'Plan, code, warehouse or name')}
              value={search}
              onChange={(search) => change({ search })}
              onEnter={() => { if (search.trim() && total === 1 && pagination.rows[0] && !refresh) openBatch(pagination.rows[0].id) }}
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
                {view !== 'history' && (
                  <option value="awaitingFinal">{tr('待终审', 'Awaiting final review')}</option>
                )}
                {(view === 'history'
                  ? [...closedFilters, 'VOID']
                  : ['DRAFT', 'SUBMITTED', 'IN_REVIEW', 'RETURNED', ...closedFilters, 'VOID']
                ).map((s) => (
                  <option key={s} value={s}>
                    {s === 'RETURNED' ? systemText('退回修改') : planStateLabel(s)}
                  </option>
                ))}
              </select>
              <ChevronDown size={14} />
            </div>
            {listFilterActive && (
              <button className="text-button plan-list-reset" onClick={clearFilters}>
                {tr('清除筛选', 'Clear filters')}
              </button>
            )}
          </div>
          {total ? (
            <div className="table-scroll plan-queue-scroll">
              <table className="batch-table">
                <thead>
                  <tr>
                    <th>{systemText('计划 / 仓库')}</th>
                    <th>{systemText('状态')}</th>
                    <th>{reviewer && view !== 'history' ? systemText('未复审') : systemText('计划行')}</th>
                    <th>{systemText('更新时间')}</th>
                    <th />
                  </tr>
                </thead>
                <tbody className="queue-rows">
                  {pagination.rows.map((b) => {
                    const expanded = b.id === previewId
                    return (
                      <Fragment key={b.id}>
                        <tr className={expanded ? 'overview-selected' : undefined}>
                          <td>
                            <div className="queue-plan-name">
                              <button
                                id={'plan-title-' + b.id}
                                className="row-link"
                                onPointerEnter={preparePlanView}
                                onFocus={preparePlanView}
                                onClick={() => openBatch(b.id)}
                              >
                                {b.title}
                              </button>
                              {b.can_rename && <RenameButton plan={b} open={() => setRenaming(b)} />}
                            </div>
                            <small>
                              <WarehouseLabel code={b.warehouse} name={b.warehouse_name} /> <span>·</span>{' '}
                              {b.owner !== user.id && <>{b.owner_name} <span>·</span>{' '}</>}
                              {b.number} <span>·</span> <span className="plan-period-version">{periodLabel(b.period, b.period_info?.label)} · V{b.version}</span>
                            </small>
                            {b.has_release && !b.orders && !b.first_release && <small>{tr('已有放行记录', 'Released lines available')}</small>}
                            <div className="order-status">
                              <PlannerMetric batch={b} own={planner && b.owner === user.id} notify={notify} />
                              {b.orders && <>
                                {b.state === 'RETURNED' && <span>
                                  {tr('累计放行 ', 'Released ')}{b.orders.total}
                                  {!!b.summary.return_requested && <> · {tr('待修改 ', 'Revise ')}{b.summary.return_requested}</>}
                                </span>}
                                <OrderLink summary={b.orders} open={() => setOrdering(b.id)} />
                              </>}
                            </div>
                          </td>
                          <td>
                            <Badge
                              value={b.state}
                              label={
                                b.state === 'RETURNED' && b.orders && b.orders.latest.seq === b.version - 1
                                  ? tr('放行并退回', 'Released with returns')
                                  : b.state === 'SUBMITTED'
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
                              {b.can_delete && <DeletePlanButton plan={b} onClick={() => setRemoving(b)} />}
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
                            <td colSpan={5} id={'overview-' + b.id}>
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
              ) : listFilterActive ? null : (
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
          {pagination.pages > 1 && (
            <div className="plan-list-pages">
              <span>{pagination.start + 1}–{pagination.start + pagination.rows.length} / {total} {planUnit(total)}</span>
              <PageNavigator page={pagination.page} pages={pagination.pages} disabled={false} onPage={changePage} />
            </div>
          )}
        </section>
      </div>
      {files && <FileJobs close={() => setFiles(false)}
        openPlan={(id, round) => {if (openBatch(id, false, { section: 'round', round, files: true })) setFiles(false)}} />}
      {ordering !== null && <OrderDesk loadAll batch={ordering}
        close={() => setOrdering(null)} changed={() => void load(false)} />}
      {bin && <PlanBin admin={admin} manageFirst={bin === 'manage'} notify={notify} close={() => setBin(null)} refresh={() => void load(true)} />}
      {renaming && <RenamePlan plan={renaming} notify={notify} close={() => setRenaming(null)}
        saved={() => void load(true)} refresh={() => void load(true)} />}
      {removing && <PlanConfirmation action={{ kind: 'move', plan: removing }} admin={admin}
        notify={notify} close={() => setRemoving(null)} refresh={() => void load(true)} />}
    </>
  )
}
