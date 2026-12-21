import { AlertCircle, ArrowRight, ChevronLeft, ChevronRight, Save, X } from 'lucide-react'
import { FormEvent, useEffect, useRef, useState } from 'react'
import { date, flagLabels, fmt, reasonLabel } from '../api'
import { CopyMaterial, DrawerTabs } from '../DrawerInteractions'
import { systemText, tr } from '../i18n'
import MaterialTrail, { TrailDownload } from '../MaterialTrail'
import { planMessage, tableDisplay } from '../planMessages'
import PlanReference, { referenceLabels } from '../PlanReference'
import ReviewForm, { ReasonOptions } from '../ReviewForm'
import ReviewPendingLabel from '../ReviewPendingLabel'
import { ReviewProgress } from '../ReviewProgress'
import PartService from './PartService'
import DmsReference from './DmsReference'
import { RowEvidence } from '../RowEvidence'
import { usesOpenOrders } from '../stockBasis'
import { Badge, DialogLayer, Notice } from '../ui'
function adjustmentValue(key: string, value: unknown) {
  if (key === 'monthly_sales' && value && typeof value === 'object')
    return Object.values(value)
      .map((v) => v ?? '—')
      .join(' / ')
  if (key === 'is_key_model' && typeof value === 'boolean') return value ? systemText('是') : systemText('否')
  const text = String(value ?? systemText('未填写'))
  return key === 'reason_code' ? reasonLabel(text) : text
}

export default function ItemDrawer({
  row,
  warehouse,
  ver,
  tab,
  setTab,
  editable,
  reviewing,
  position,
  total,
  onMove,
  onDirty,
  onClose,
  onSave,
  onReview,
}: {
  tab: string
  setTab: (tab: string) => void
  row: any
  warehouse: string
  ver: any
  editable: boolean
  reviewing: boolean
  position: number
  total: number
  onMove: (index: number) => Promise<void>
  onDirty: (v: boolean) => void
  onClose: () => void
  onSave: (v: any, next: boolean) => Promise<void>
  onReview: (v: any, next: boolean) => Promise<void>
}) {
  const i = row.input,
    r = row.result
  const useOpenOrders = usesOpenOrders(ver.rule)
  const oldV3 = ver.rule?.model === 'V3' && !ver.rule.v3_revision
  const terms = useOpenOrders
    ? [i.on_hand_qty, i.open_order_net_qty, i.sea_plan_qty, i.air_plan_qty]
    : oldV3
      ? [i.on_hand_qty, i.net_supply_before_plan, i.sea_plan_qty]
      : [i.net_supply_before_plan, i.sea_plan_qty, i.air_plan_qty]
  const supply = useOpenOrders ? i.open_order_net_qty : i.net_supply_before_plan
  const supplyLabel = systemText(useOpenOrders ? '未清数量' : '净库存')
  const uom = String(i.uom || 'PCS')
    .trim()
    .toUpperCase()
  const unit = ['PCS', 'EA'].includes(uom) ? 'pcs' : uom
  const revision = row.quantity_revision
  const returning = !!revision?.history?.length
  const prior = row.previous_decision
  const history = row.return_feedback
  const recent = !history || history.seq === ver.seq - 1
  const canAdopt = returning && row.return_requested && (prior?.adjusted_plan != null || prior?.adjusted_air != null)
  const initial = {
    sea_plan_qty: i.sea_plan_qty ?? '',
    air_plan_qty: i.air_plan_qty ?? '',
    reason_code: i.reason_code || '',
    reason: i.reason || '',
    air_reason: i.air_reason || '',
  }
  const [values, setValues] = useState(initial),
    [pendingAction, setPendingAction] = useState<'previous' | 'next' | 'save' | 'save-next' | null>(null),
    [error, setError] = useState(''),
    [reviewDirty, setReviewDirty] = useState(false)
  const [reference, setReference] = useState<Record<string, string | string[]>>({})
  const working = useRef(false),
    busy = pendingAction !== null
  const dirty =
    reviewDirty ||
    Object.keys(reference).length > 0 ||
    Object.keys(initial).some(
      (k) => String(values[k as keyof typeof values]) !== String(initial[k as keyof typeof initial]),
    )
  useEffect(() => {
    onDirty(dirty)
    return () => onDirty(false)
  }, [dirty, onDirty])
  function mayLeave() {
    return !busy && (!dirty || window.confirm(systemText('放弃本条未保存的修改？')))
  }
  function close() {
    if (mayLeave()) onClose()
  }
  async function run(kind: NonNullable<typeof pendingAction>, action: () => Promise<void>) {
    if (working.current) return
    working.current = true
    setPendingAction(kind)
    setError('')
    try {
      await action()
    } catch (e: any) {
      setError(e.message)
    } finally {
      working.current = false
      setPendingAction(null)
    }
  }
  function move(index: number) {
    if (mayLeave()) void run(index < position ? 'previous' : 'next', () => onMove(index))
  }
  function save(e: FormEvent) {
    e.preventDefault()
    const next = ((e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement)?.value === 'next'
    void run(next ? 'save-next' : 'save', () => onSave({ ...values, reference }, next))
  }
  return (
    <DialogLayer drawer position={position} title={systemText('物料详情 ') + i.material_code} onClose={close}>
      <aside className="drawer">
        <div className="drawer-head">
          <div>
            <CopyMaterial code={String(i.material_code)} />
            <h2>{i.material_name || '—'}</h2>
            <span>{i.material_abc || systemText('未分类')}</span>
          </div>
          <button
            className="icon-button"
            disabled={busy}
            onClick={close}
            aria-label={systemText('关闭物料详情')}
          >
            <X size={21} />
          </button>
        </div>
        {reviewing && <ReviewProgress reviewed={ver.summary.reviewed} total={ver.summary.total} />}
        <div className="drawer-queue">
          <button
            className="text-button"
            disabled={busy || position <= 0}
            aria-busy={pendingAction === 'previous' || undefined}
            onClick={() => move(position - 1)}
          >
            <ReviewPendingLabel busy={pendingAction === 'previous'} waiting={systemText('正在读取…')}>
              <ChevronLeft size={15} />
              {systemText('上一条')}
            </ReviewPendingLabel>
          </button>
          <span>
            {position + 1} / {total}
          </span>
          <button
            className="text-button"
            disabled={busy || position + 1 >= total}
            aria-busy={pendingAction === 'next' || undefined}
            onClick={() => move(position + 1)}
          >
            <ReviewPendingLabel busy={pendingAction === 'next'} waiting={systemText('正在读取…')}>
              {systemText('下一条')}
              <ChevronRight size={15} />
            </ReviewPendingLabel>
          </button>
        </div>
        <DrawerTabs tab={tab} setTab={setTab} busy={busy} />
        <div className="drawer-body">
          {error && <Notice message={error} tone="error" />}
          {tab === 'trail' && (
            <section className="drawer-trail">
              <div className="record-toolbar">
                <strong>{tr('截至第 ' + ver.seq + ' 版', 'Through version ' + ver.seq)}</strong>
                <TrailDownload version={ver.id} code={i.material_code} />
              </div>
              <MaterialTrail version={ver.id} code={i.material_code} />
            </section>
          )}
          <div className="drawer-plan-context" hidden={tab === 'trail'}>
            <div className="drawer-result">
              <Badge
                value={
                  ['ERROR', 'PENDING'].includes(r.data_status)
                    ? r.data_status
                    : r.review_mode === 'AUTO'
                      ? r.quantity_status
                      : r.review_mode
                }
              />
              {!r.basis_pending && (
                <>
                  <span>
                    {systemText('未来库存')} <b>{fmt(r.future_qty)}</b>
                  </span>
                  <span>
                    {systemText('合理区间')}{' '}
                    <b>
                      {fmt(r.lower)} — {fmt(r.upper)}
                    </b>
                  </span>
                </>
              )}
            </div>
            {history && (
              <div className="advice-box feedback-detail">
                <strong>
                  {[tr('历史退回意见', 'Prior return feedback'), 'V' + history.seq, history.reviewer_name,
                    history.reviewed_at && date(history.reviewed_at)].filter(Boolean).join(' · ')}
                </strong>
                {history.reason_code && <p>{reasonLabel(history.reason_code)}</p>}
                {history.reason && <p>{history.reason}</p>}
                {recent && prior && <SavedTrial decision={prior} />}
              </div>
            )}
            <RowEvidence row={row} />
            <DmsReference key={ver.id + '/' + row.id} version={ver.id} rowId={row.id} />
            <PartService key={ver.id + row.id} version={ver.id} rowId={row.id} warehouse={warehouse} />
            {row.submission_override && (
              <div className="advice-box">
                <strong>
                  {systemText(row.submission_override.mode === 'advisory' ? '提交时有提醒' : '带问题提交')}
                </strong>
                <p>
                  {[
                    row.submission_override.user_name,
                    row.submission_override.at && date(row.submission_override.at),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
                {row.submission_override.issues?.length > 0 && (
                  <p>
                    {[
                      ...new Set<string>(
                        row.submission_override.issues.map((x: any) => planMessage(x.message)),
                      ),
                    ].join(' · ')}
                  </p>
                )}
                {row.submission_override.reason && <p>{row.submission_override.reason}</p>}
              </div>
            )}
            {row.decision?.forced && (
              <Notice
                message={[
                  systemText('例外终审'),
                  row.decision.reviewer_name,
                  row.decision.at && date(row.decision.at),
                  row.decision.reason,
                ]
                  .filter(Boolean)
                  .join(' · ')}
              />
            )}
            {r.errors.map((e: any, n: number) => (
              <Notice key={n} message={planMessage(e.message)} tone="error" />
            ))}
            {r.turnover_warning && (
              <div className="advice-box exception">
                <strong>{planMessage(r.turnover_warning)}</strong>
                <p>
                  {systemText('补货后可用')} {fmt(r.future_days)} {systemText('天。')}
                </p>
              </div>
            )}
            {r.delay_replenishment && (
              <div className="advice-box exception">
                <strong>{systemText('建议延迟补货')}</strong>
                <p>
                  {r.review_mode === 'EXEMPT'
                    ? tr(
                        `近半年无销量，${supplyLabel} ${fmt(supply)} ${unit}。`,
                        `No sales in six months. ${supplyLabel}: ${fmt(supply)} ${unit}.`,
                      )
                    : tr(
                        `在库周转 ${fmt(r.on_hand_months)} 个月，${supplyLabel}周转 ${fmt(Number(r.pipeline_days) / 30)} 个月。`,
                        `On-hand cover is ${fmt(r.on_hand_months)} months. ${supplyLabel} cover is ${fmt(Number(r.pipeline_days) / 30)} months.`,
                      )}
                </p>
              </div>
            )}
            {r.manual_flags.length > 0 && (
              <div className="flag-list">
                {r.manual_flags.map((f: string) => (
                  <span key={f}>
                    <AlertCircle size={14} />
                    {flagLabels[f]}
                  </span>
                ))}
              </div>
            )}
          </div>
          <div hidden={tab !== 'action'} inert={busy || undefined}>
            {row.adjustment && (
              <details className="adjustment">
                <summary>
                  {systemText('最近一次调整 ·')} {date(row.adjustment.at)}
                </summary>
                {Object.entries(row.adjustment.after)
                  .filter(([key]) => key !== 'month_labels')
                  .map(([key, val]) => (
                    <p key={key}>
                      {(
                        {
                          sea_plan_qty: systemText('海运'),
                          air_plan_qty: systemText('空运'),
                          reason: systemText('说明'),
                          reason_code: systemText('原因类别'),
                          air_reason: systemText('空运说明'),
                        } as any
                      )[key] || systemText(referenceLabels[key] || key)}
                      ：{adjustmentValue(key, row.adjustment.before[key])} → {adjustmentValue(key, val)}
                    </p>
                  ))}
                {row.adjustment.review_reason && <p>{systemText('数量已调整，请复核原说明是否仍适用。')}</p>}
              </details>
            )}
            {r.review_mode === 'AUTO' && ['WITHIN', 'BELOW', 'ABOVE'].includes(r.quantity_status) && (
              <div
                className={
                  'advice-box ' +
                  (r.quantity_status !== 'WITHIN' || r.sea_feasible === false ? 'exception' : '')
                }
              >
                <strong>
                  {r.quantity_status === 'WITHIN'
                    ? systemText('计划数量在合理区间内')
                    : r.sea_feasible === false
                      ? systemText('已有供给需要进一步核对')
                      : r.quantity_status === 'BELOW'
                        ? systemText('建议适当增加海运计划')
                        : systemText('建议适当减少海运计划')}
                </strong>
                <p>
                  {r.sea_feasible === false
                    ? tr(
                        `本次海运即使减到 0，仍有 ${fmt(r.residual_excess)} ${unit}超出库存上限。`,
                        `Even with no sea freight, stock exceeds the maximum by ${fmt(r.residual_excess)} ${unit}.`,
                      )
                    : r.sea_feasible
                      ? tr(
                          `海运可行范围为 ${fmt(r.sea_lower)}–${fmt(r.sea_upper)} ${unit}，建议本次海运 ${fmt(r.suggested_sea_qty)} ${unit}。`,
                          `Sea freight range: ${fmt(r.sea_lower)}–${fmt(r.sea_upper)} ${unit}. Suggested quantity: ${fmt(r.suggested_sea_qty)} ${unit}.`,
                        )
                      : planMessage(r.explanation)}
                </p>
                {editable && r.sea_feasible && r.quantity_status !== 'WITHIN' && (
                  <button
                    type="button"
                    className="text-button"
                    onClick={() => setValues({ ...values, sea_plan_qty: r.suggested_sea_qty })}
                  >
                    {systemText('填入建议海运量')} <ArrowRight size={13} />
                  </button>
                )}
              </div>
            )}
            {!r.basis_pending && r.data_status !== 'ERROR' && r.review_mode !== 'AUTO' && (
              <p className="explanation">
                {r.review_mode === 'EXEMPT'
                  ? systemText('本物料免数量审核。')
                  : systemText('按实际市场需求判断，可补充需求依据。')}
              </p>
            )}
            {r.sales_trend && (
              <div className="review-indicators">
                <span>{tr('销量趋势', 'Sales trend')} <strong>{tableDisplay('sales_trend', r.sales_trend)}</strong></span>
                <span>{tr('是否可以空运', 'Air freight allowed')} <strong className={r.air_allowed === '否' ? 'text-coral' : ''}>
                  {tableDisplay('air_allowed', r.air_allowed)}</strong></span>
                {r.air_allowed !== '是' && Number(values.air_plan_qty) > 0 && (
                  <span className="text-coral">{r.air_allowed === '否'
                    ? tr('不可运输方式包含 AIR，请核对空运数量。', 'AIR is excluded. Check the air quantity.')
                    : tr('缺少运输限制数据，请核实空运条件。', 'No transport data. Verify air eligibility.')}</span>
                )}
              </div>
            )}
            {returning && (
              <section className="quantity-rounds">
                <div className="quantity-baseline">
                  <strong>{tr('首次申报', 'Original')}</strong>
                  <span>{tr('海运', 'Sea')} {fmt(revision.original[0])}</span>
                  <span>{tr('空运', 'Air')} {fmt(revision.original[1])}</span>
                  {editable && <button type="button" className="text-button" disabled={busy}
                    onClick={() => setValues({...values, sea_plan_qty: String(revision.original[0] ?? 0), air_plan_qty: String(revision.original[1] ?? 0)})}>
                    {tr('恢复原计划', 'Restore original')}
                  </button>}
                </div>
                {revision.history.length > 1 && <details>
                  <summary>{tr('历次提交量', 'Submission history')}</summary>
                  {revision.history.map(([seq,sea,air]: [number,string,string]) =>
                    <div className="quantity-baseline" key={seq}>
                      <strong>V{seq}</strong><span>{tr('海运', 'Sea')} {fmt(sea)}</span><span>{tr('空运', 'Air')} {fmt(air)}</span>
                    </div>)}
                </details>}
                {editable && canAdopt && <div className="quantity-baseline">
                  <strong>{tr('复审建议', 'Reviewer suggestion')}</strong>
                  {prior.adjusted_plan != null && <span>{tr('海运', 'Sea')} {fmt(prior.adjusted_plan)}</span>}
                  {prior.adjusted_air != null && <span>{tr('空运', 'Air')} {fmt(prior.adjusted_air)}</span>}
                  <button type="button" className="text-button" disabled={busy} onClick={() => setValues({
                    ...values, sea_plan_qty: prior.adjusted_plan ?? values.sea_plan_qty,
                    air_plan_qty: prior.adjusted_air ?? values.air_plan_qty,
                  })}>{tr('采纳建议', 'Apply suggestion')}</button>
                </div>}
                {!editable && <div className="quantity-baseline">
                  <strong>{tr('本版提交', 'Submitted')}</strong>
                  <span>{tr('海运', 'Sea')} {fmt(i.sea_plan_qty)}</span>
                  <span>{tr('空运', 'Air')} {fmt(i.air_plan_qty)}</span>
                </div>}
              </section>
            )}
            {editable ? (
              <form onSubmit={save}>
                <div className="form-grid">
                  <label>
                    {returning ? tr('海运调整后数量','Revised sea quantity') : systemText('本次海运')}
                    <input required={returning}
                      type="number"
                      min="0"
                      step={i.quantity_step || 1}
                      value={values.sea_plan_qty}
                      onChange={(e) => setValues({ ...values, sea_plan_qty: e.target.value })}
                    />
                  </label>
                  <label>
                    {returning ? tr('空运调整后数量','Revised air quantity') : systemText('本次空运')}
                    <input required={returning}
                      type="number"
                      min="0"
                      step={i.quantity_step || 1}
                      value={values.air_plan_qty}
                      onChange={(e) => setValues({ ...values, air_plan_qty: e.target.value })}
                    />
                  </label>
                </div>
                <label>
                  {systemText('原因类别')}
                  <select
                    value={values.reason_code}
                    onChange={(e) => setValues({ ...values, reason_code: e.target.value })}
                  >
                    <option value="">{systemText('选填')}</option>
                    <ReasonOptions current={values.reason_code} />
                  </select>
                </label>
                <label>
                  {systemText('计划说明')}
                  <textarea
                    aria-label={systemText('计划说明')}
                    rows={4}
                    value={values.reason}
                    onChange={(e) => setValues({ ...values, reason: e.target.value })}
                    maxLength={2000}
                  />
                </label>
                {Number(values.air_plan_qty) > 0 && (
                  <label>
                    {systemText('空运必要性')}
                    <textarea
                      rows={3}
                      value={values.air_reason}
                      onChange={(e) => setValues({ ...values, air_reason: e.target.value })}
                      placeholder={systemText('选填')}
                    />
                  </label>
                )}
                <div className="modal-actions">
                  <button
                    className={position + 1 < total ? 'secondary' : 'primary'}
                    disabled={busy}
                    aria-busy={pendingAction === 'save' || undefined}
                  >
                    <ReviewPendingLabel busy={pendingAction === 'save'} waiting={systemText('正在保存…')}>
                      <Save size={16} />
                      {systemText('保存并关闭')}
                    </ReviewPendingLabel>
                  </button>
                  {position + 1 < total && (
                    <button
                      className="primary"
                      value="next"
                      disabled={busy}
                      aria-busy={pendingAction === 'save-next' || undefined}
                    >
                      <ReviewPendingLabel
                        busy={pendingAction === 'save-next'}
                        waiting={systemText('正在保存…')}
                      >
                        {systemText('保存并下一条')}
                        <ChevronRight size={16} />
                      </ReviewPendingLabel>
                    </button>
                  )}
                </div>
              </form>
            ) : (
              <div className="read-reasons">
                <h3>{systemText('计划员说明')}</h3>
                {i.reason_code && <p>{reasonLabel(i.reason_code)}</p>}
                <p>{i.reason || systemText('未填写例外说明')}</p>
                {i.air_reason && (
                  <>
                    <h3>{systemText('空运必要性')}</h3>
                    <p>{i.air_reason}</p>
                  </>
                )}
              </div>
            )}
            {row.return_requested && row.return_reason && row.return_reason !== history?.reason && (
              <Notice raw message={systemText('本行退回原因 · ') + row.return_reason} />
            )}
            {editable && row.previous_decision && (!history || (!recent && row.return_requested)) && (
              <details className="adjustment">
                <summary>{systemText('上版复审意见')}</summary>
                <Badge value={row.previous_decision.status} />
                {row.previous_decision.reason_code && <p>{reasonLabel(row.previous_decision.reason_code)}</p>}
                {row.previous_decision.reason && <p>{row.previous_decision.reason}</p>}
                <SavedTrial decision={row.previous_decision} />
                <small>
                  {row.previous_decision.reviewer_name} · {date(row.previous_decision.reviewed_at)}
                </small>
              </details>
            )}
            {row.decision && (
              <div className={'decision-box ' + row.decision.status.toLowerCase()}>
                <Badge value={row.decision.status} />
                {row.decision.reason_code && <p>{reasonLabel(row.decision.reason_code)}</p>}
                {row.decision.reason && <p>{row.decision.reason}</p>}
                <SavedTrial decision={{ ...row.decision, adjusted_advice: row.table_values?.adjusted_decision }} />
                <small>
                  {row.decision.reviewer_name} · {date(row.decision.reviewed_at)}
                </small>
              </div>
            )}

            {reviewing && (
              <ReviewForm
                row={row}
                trialPath={
                  ver.rule?.model === 'V4' && !r.basis_pending
                    ? `/versions/${ver.id}/items/${row.id}/adjusted-advice`
                    : undefined
                }
                previous={{
                  ...row.decision,
                  order_total: row.quantity_context?.suggested_total,
                  declared_total: row.quantity_context?.declared_total,
                }}
                flags={r.manual_flags}
                exceptionCount={row.approval_status === 'EXCEPTION_APPROVED' ? 1 : 0}
                hasNext={position + 1 < total}
                onDirty={setReviewDirty}
                onConfirm={(v, next) => run(next ? 'save-next' : 'save', () => onReview(v, next))}
              />
            )}
          </div>
          {tab === 'reference' && (
            <form onSubmit={save}>
              <PlanReference
                calculatedValueFlag={ver.rule?.model === 'V4'}
                useOpenOrders={usesOpenOrders(ver.rule)}
                requireSales={!!ver.rule.v3_revision}
                input={i}
                basis={r.master_basis}
                changes={reference}
                onChange={setReference}
                readOnly={!editable || busy}
                componentNet={ver.snapshot?.net_mode === 'COMPONENTS'}
              />
              {editable && (
                <div className="modal-actions">
                  <button
                    className="primary"
                    disabled={busy}
                    aria-busy={pendingAction === 'save' || undefined}
                  >
                    <ReviewPendingLabel busy={pendingAction === 'save'} waiting={systemText('正在保存…')}>
                      <Save size={16} />
                      {systemText('保存并重算')}
                    </ReviewPendingLabel>
                  </button>
                </div>
              )}
            </form>
          )}
          {tab === 'evidence' && r.basis_pending && (
            <p className="muted">{systemText('补充本行基础数据后可查看计算结果。')}</p>
          )}
          {tab === 'evidence' && !r.basis_pending && (
            <>
              <h3>{systemText('本行计算过程')}</h3>
              <div className="formula-chain">
                <div>
                  <span>01</span>
                  <section>
                    <strong>{systemText(useOpenOrders ? '未清数量' : '审核前净额')}</strong>
                    <b>{fmt(supply)}</b>
                    <p>
                      {useOpenOrders
                        ? systemText('在途＋在订－缺货')
                        : ver.snapshot?.basis || systemText('本次计划提供的库存、在途、在订减需求净额')}
                    </p>
                  </section>
                </div>
                <div>
                  <span>02</span>
                  <section>
                    <strong>{systemText('本次下单后的未来库存')}</strong>
                    <p className="formula">
                      {terms
                        .map((value) =>
                          fmt(useOpenOrders && r.data_status !== 'ERROR' ? (value ?? 0) : value),
                        )
                        .join(' + ')}{' '}
                      = <b>{fmt(r.future_qty)}</b>
                    </p>
                    <small>
                      {systemText(
                        useOpenOrders
                          ? '在库数量 + 未清数量 + 海运 + 空运'
                          : oldV3
                            ? '在库数量 + 审核前净额 + 海运'
                            : '审核前净额 + 海运 + 空运',
                      )}
                    </small>
                  </section>
                </div>
                <div>
                  <span>03</span>
                  <section>
                    <strong>{r.rule_id || systemText('人工判断')}</strong>
                    <p>{planMessage(r.explanation)}</p>
                    <dl>
                      <dt>{systemText('更换率目标库存')}</dt>
                      <dd>{fmt(i.replacement_target)}</dd>
                      <dt>{systemText('销量目标库存')}</dt>
                      <dd>{fmt(i.sales_target)}</dd>
                      <dt>{systemText('月均销量较大值 m')}</dt>
                      <dd>{fmt(r.m)}</dd>
                      <dt>{systemText('装车量')}</dt>
                      <dd>{fmt(i.fleet_qty)}</dd>
                      {'advice' in r && (
                        <>
                          <dt>{systemText('备件保有量')}</dt>
                          <dd>{fmt(i.vehicle_parc)}</dd>
                          <dt>{systemText('车型')}</dt>
                          <dd>{i.vehicle_model || '—'}</dd>
                          <dt>{systemText('在库周转（月）')}</dt>
                          <dd>{r.m === '0' ? systemText('无销量') : fmt(r.on_hand_months)}</dd>
                          <dt>{systemText('补货后周转（天）')}</dt>
                          <dd>{r.m === '0' ? systemText('无销量') : fmt(r.future_days)}</dd>
                          <dt>{systemText('审批建议')}</dt>
                          <dd>{planMessage(r.advice)}</dd>
                          {i.source_note && (
                            <>
                              <dt>{systemText('备注')}</dt>
                              <dd>{i.source_note}</dd>
                            </>
                          )}
                        </>
                      )}
                      <dt>{systemText('稳态更换率')}</dt>
                      <dd>
                        {i.replacement_rate == null
                          ? systemText('未提供')
                          : fmt(Number(i.replacement_rate) * 100) + '%'}
                      </dd>
                      <dt>{systemText('重点车型')}</dt>
                      <dd>
                        {i.is_key_model === true
                          ? systemText('是')
                          : i.is_key_model === false
                            ? systemText('否')
                            : systemText('未提供')}
                      </dd>
                      <dt>{systemText('原始区间')}</dt>
                      <dd>
                        {fmt(r.lower_raw)} — {fmt(r.upper_raw)}
                      </dd>
                      <dt>{systemText('取整后区间')}</dt>
                      <dd>
                        {fmt(r.lower)} — {fmt(r.upper)}
                      </dd>
                    </dl>
                  </section>
                </div>
              </div>
              <details className="evidence-details">
                <summary>{systemText('命中关键词与分类')}</summary>
                {Object.entries(r.matched_keywords).map(
                  ([group, words]: [string, any]) =>
                    words.length > 0 && (
                      <p key={group}>
                        {
                          (
                            {
                              small: systemText('小件'),
                              maintenance: systemText('保养件'),
                              dangerous: systemText('危包'),
                              manual: systemText('用品精品'),
                              no_stock: systemText('不备货'),
                            } as any
                          )[group]
                        }
                        ：{words.join(tr('、', ', '))}
                      </p>
                    ),
                )}
                {r.override && (
                  <p>
                    {systemText('按当前规则版本覆盖为：')}
                    {r.override}
                  </p>
                )}
              </details>
              <details className="evidence-details">
                <summary>{systemText('数据来源与审核参数')}</summary>
                <p>
                  {i.source?.file &&
                    [i.source.file, i.source.sheet, tr(`第 ${i.source.row} 行`, `row ${i.source.row}`)].join(
                      ' / ',
                    )}
                </p>
                <p>
                  {i.reference_origin === 'planner'
                    ? systemText('计划员已维护本行基础数据')
                    : ver.snapshot?.name || systemText('基础数据来自本次计划')}
                </p>
                <p>
                  {systemText('规则：')}
                  {ver.rule.name}
                </p>
                {i.plan_source && (
                  <p>
                    {systemText('计划来源：')}
                    {i.plan_source.file} / {i.plan_source.sheet} /{' '}
                    {tr(`第 ${i.plan_source.row} 行`, `row ${i.plan_source.row}`)}
                  </p>
                )}
                <small>{r.precision_version}</small>
                <dl>
                  {Object.entries(ver.rule.params).map(([key, val]) => (
                    <div className="parameter-evidence" key={key}>
                      <dt>{key === 'sales_trend_ratio' ? tr('销量趋势大幅变化比例', 'Sales trend threshold') : key}</dt>
                      <dd>{fmt(val)}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            </>
          )}
        </div>
      </aside>
    </DialogLayer>
  )
}

function SavedTrial({ decision }: { decision: any }) {
  return decision?.adjusted_plan == null && decision?.adjusted_air == null ? null : (
    <p>
      {decision.adjusted_plan != null && <>{tr('建议海运量', 'Suggested sea quantity')} {fmt(decision.adjusted_plan)} · </>}
      {decision.adjusted_air != null && <>{tr('建议空运量', 'Suggested air quantity')} {fmt(decision.adjusted_air)} · </>}
      {planMessage(decision.adjusted_advice || '')}
    </p>
  )
}
