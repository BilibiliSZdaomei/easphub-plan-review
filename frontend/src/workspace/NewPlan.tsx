import { ArrowRight } from 'lucide-react'
import { FormEvent, useEffect, useState } from 'react'
import { api, localDay } from '../api'
import { systemText, warehouseName } from '../i18n'
import { PlanName, usePlanName } from './PlanName'
import { currentWeek, weekLabel } from '../periods'
import SnapshotPicker from '../SnapshotPicker'
import { Modal, Notice, useFormExit } from '../ui'
import { WarehouseSelect } from '../WarehouseLabel'
import { CreationPreview } from '../Workflow'
export default function NewPlan({
  warehouses,
  initialWarehouse,
  plannerName,
  onClose,
  onCreated,
}: {
  warehouses: any[]
  initialWarehouse: string
  plannerName: string
  onClose: () => void
  onCreated: (b: any) => void
}) {
  const [initial] = useState(() => ({
    warehouse: warehouses.some((w) => w.code === initialWarehouse)
      ? initialWarehouse
      : warehouses.length === 1
        ? warehouses[0].code
        : '',
    period: localDay(new Date().toISOString()).slice(0, 7),
  }))
  const [warehouse, setWarehouse] = useState(initial.warehouse),
    [snaps, setSnaps] = useState<any[]>([]),
    [snapshot, setSnapshot] = useState(''),
    [loadingSnaps, setLoadingSnaps] = useState(false),
    [reuse, setReuse] = useState(false),
    [period, setPeriod] = useState(initial.period),
    [periodKind, setPeriodKind] = useState('month'),
    [usePlan, setUsePlan] = useState(true),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('')
  const [expectedRule, setExpectedRule] = useState('')
  const selected = warehouses.find((w) => w.code === warehouse)
  const name = usePlanName(selected?.market_name || selected?.market || '', plannerName)
  const dirty =
    warehouse !== initial.warehouse ||
    name.dirty ||
    period !== initial.period ||
    periodKind !== 'month' ||
    !usePlan ||
    !!snapshot
  const close = useFormExit(dirty, busy, onClose)
  useEffect(() => {
    let active = true
    setSnaps([])
    setSnapshot('')
    setError('')
    if (!warehouse || !reuse) {
      setLoadingSnaps(false)
      return
    }
    setLoadingSnaps(true)
    api('/snapshots?warehouse=' + encodeURIComponent(warehouse))
      .then((r) => {
        if (active) setSnaps(r)
      })
      .catch((e) => {
        if (active) setError(e.message)
      })
      .finally(() => {
        if (active) setLoadingSnaps(false)
      })
    return () => {
      active = false
    }
  }, [warehouse, reuse])
  async function create(e: FormEvent) {
    e.preventDefault()
    if (
      busy ||
      !name.valid ||
      !warehouse ||
      !expectedRule ||
      (snapshot &&
        !snaps.some((s) => s.id === snapshot && (s.warehouse === warehouse || s.warehouse === 'EUROPE')))
    )
      return
    setBusy(true)
    setError('')
    try {
      const b = await api('/batches', {
        warehouse,
        expected_rule_id: expectedRule,
        snapshot_id: snapshot || null,
        ...name.fields,
        period,
        use_snapshot_plan: !!snapshot && usePlan,
      })
      onCreated(b)
    } catch (e: any) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title={systemText('新建计划')} closeDisabled={busy} onClose={close}>
      <form onSubmit={create} className="modal-body">
        {error && <Notice message={error} tone="error" />}
        <div className="form-grid new-plan-fields">
          <label>
            {systemText('仓库')}
            <WarehouseSelect
              value={warehouse}
              required
              disabled={busy}
              onChange={(e) => {
                if (e.target.value !== warehouse) {
                  setWarehouse(e.target.value)
                  setSnapshot('')
                  setSnaps([])
                }
              }}
            >
              <option value="">{systemText('请选择仓库')}</option>
              {warehouses.map((w) => (
                <option key={w.code} value={w.code}>
                  {warehouseName(w.name)}
                </option>
              ))}
            </WarehouseSelect>
          </label>
          <label>
            {systemText('周期')}
            <select
              value={periodKind}
              disabled={busy}
              onChange={(e) => {
                const kind = e.target.value
                const next = kind === 'week' ? currentWeek() : localDay(new Date().toISOString()).slice(0, 7)
                setPeriodKind(kind)
                setPeriod(next)
              }}
            >
              <option value="month">{systemText('按月')}</option>
              <option value="week">{systemText('按周')}</option>
            </select>
          </label>
          <label>
            {systemText('计划周期')}
            <input
              type={periodKind}
              value={period}
              disabled={busy}
              onChange={(e) => {
                const next = e.target.value
                setPeriod(next)
              }}
              required
            />
            {periodKind === 'week' && <small>{weekLabel(period)}</small>}
          </label>
          <PlanName name={name} busy={busy} />
        </div>
        <details
          className="reuse-data"
          onToggle={(e) => {
            setReuse(e.currentTarget.open)
            if (!e.currentTarget.open) setSnapshot('')
          }}
        >
          <summary>{systemText('使用已有仓库数据（选填）')}</summary>
          <SnapshotPicker
            label={systemText('仓库快照')}
            required={false}
            snapshots={snaps}
            value={snapshot}
            onChange={setSnapshot}
            disabled={busy || !warehouse}
            loading={loadingSnaps}
            emptyText={systemText('暂不关联')}
            noDataText={warehouse ? systemText('本仓暂无快照，可直接创建') : systemText('请先选择仓库')}
          />
          {snapshot && (
            <label className="check-row">
              <input
                type="checkbox"
                disabled={busy}
                checked={usePlan}
                onChange={(e) => setUsePlan(e.target.checked)}
              />
              <span>{systemText('带入快照计划')}</span>
            </label>
          )}
        </details>
        <CreationPreview warehouse={warehouse} period={period} snapshot={snapshot} onRule={setExpectedRule} />
        <div className="modal-actions">
          <button type="button" className="secondary" disabled={busy} onClick={close}>
            {systemText('取消')}
          </button>
          <button
            className="primary"
            disabled={busy || !expectedRule || !warehouse || !name.valid || !period}
          >
            {busy ? systemText('正在创建…') : systemText('创建计划')}
            <ArrowRight size={16} />
          </button>
        </div>
      </form>
    </Modal>
  )
}
