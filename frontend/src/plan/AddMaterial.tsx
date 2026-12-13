import { FormEvent, useEffect, useState } from 'react'
import { api } from '../api'
import { systemText } from '../i18n'
import PlanReference from '../PlanReference'
import { usesOpenOrders } from '../stockBasis'
import { Modal, Notice, useFormExit } from '../ui'
export default function AddMaterial({
  ver,
  onClose,
  onAdd,
}: {
  ver: any
  onClose: () => void
  onAdd: (v: any) => Promise<void>
}) {
  const [q, setQ] = useState(''),
    [rows, setRows] = useState<any[]>([]),
    [code, setCode] = useState(''),
    [name, setName] = useState(''),
    [sea, setSea] = useState('0'),
    [air, setAir] = useState('0')
  const [reference, setReference] = useState<Record<string, string | string[]>>({})
  const snapshotId = ver.snapshot?.id
  const [match, setMatch] = useState<{ code: string; basis: any } | null>(null)
  const key = code.trim(),
    basis = match?.code === key ? match?.basis : null
  useEffect(() => {
    if (!key || snapshotId || !ver.rule.has_material_basis) return
    let active = true
    const timer = window.setTimeout(
      () =>
        api('/versions/' + ver.id + '/material-basis?code=' + encodeURIComponent(key))
          .then((data) => {
            if (active) setMatch(data)
          })
          .catch((e) => {
            if (active) setError(e.message)
          }),
      180,
    )
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [key, snapshotId, ver.id, ver.rule.has_material_basis])
  const [error, setError] = useState(''),
    [busy, setBusy] = useState(false)
  const close = useFormExit(
    !!code || !!name || Object.keys(reference).length > 0 || sea !== '0' || air !== '0',
    busy,
    onClose,
  )
  useEffect(() => {
    let active = true
    if (!snapshotId) return
    api('/snapshots/' + snapshotId + '/materials?q=' + encodeURIComponent(q))
      .then((data) => {
        if (active) setRows(data)
      })
      .catch((e) => {
        if (active) setError(e.message)
      })
    return () => {
      active = false
    }
  }, [q, snapshotId])
  async function add(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    const source = Object.fromEntries(
      Object.entries(reference).filter(([k]) => !Object.hasOwn(basis?.values || {}, k)),
    )
    try {
      await onAdd({
        material_code: code.trim(),
        reference: source,
        ...(!snapshotId && !basis?.values.material_name && name.trim() ? { material_name: name.trim() } : {}),
        sea_plan_qty: sea,
        air_plan_qty: air,
      })
    } catch (e: any) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal
      title={snapshotId ? systemText('从快照添加物料') : systemText('添加物料')}
      closeDisabled={busy}
      onClose={close}
    >
      <form className="modal-body" onSubmit={add}>
        {error && <Notice message={error} tone="error" />}
        {snapshotId ? (
          <>
            <label>
              {systemText('搜索物料')}
              <input
                disabled={busy}
                value={q}
                onChange={(e) => {
                  setQ(e.target.value)
                  setCode('')
                }}
                placeholder={systemText('物料号或名称')}
              />
            </label>
            <label>
              {systemText('物料')}
              <select
                disabled={busy}
                required
                value={code}
                onChange={(e) => {
                  setCode(e.target.value)
                  setReference({})
                }}
              >
                <option value="">{systemText('请选择物料')}</option>
                {rows.map((r) => (
                  <option key={r.material_code} value={r.material_code}>
                    {r.material_code} · {r.material_name}
                  </option>
                ))}
              </select>
            </label>
          </>
        ) : (
          <>
            <label>
              {systemText('物料号')}
              <input
                autoFocus
                required
                disabled={busy}
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </label>
            <label>
              {basis?.values.material_name
                ? systemText('备件描述 · 仓库主数据')
                : systemText('备件描述（选填）')}
              <input
                disabled={busy || !!basis?.values.material_name}
                value={basis?.values.material_name ?? name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
          </>
        )}
        <div className="form-grid">
          <label>
            {systemText('海运数量')}
            <input
              required
              disabled={busy}
              type="number"
              min="0"
              value={sea}
              onChange={(e) => setSea(e.target.value)}
            />
          </label>
          <label>
            {systemText('空运数量')}
            <input
              required
              disabled={busy}
              type="number"
              min="0"
              value={air}
              onChange={(e) => setAir(e.target.value)}
            />
          </label>
        </div>
        {snapshotId && ver.rule.v3_revision && code && (
          <PlanReference
            salesOnly
            useOpenOrders={usesOpenOrders(ver.rule)}
            requireSales
            input={rows.find((r) => r.material_code === code) || {}}
            changes={reference}
            onChange={setReference}
            readOnly={busy}
          />
        )}
        {!snapshotId && (
          <details className="reuse-data" open={ver.rule.v3_revision ? true : undefined}>
            <summary>{systemText('填写基础数据')}</summary>
            <PlanReference
              calculatedValueFlag={ver.rule?.model === 'V4'}
              useOpenOrders={usesOpenOrders(ver.rule)}
              requireSales={!!ver.rule.v3_revision}
              input={basis?.values || {}}
              basis={basis}
              changes={reference}
              onChange={setReference}
              readOnly={busy}
              omitDescription
            />
          </details>
        )}
        <div className="modal-actions">
          <button className="primary" disabled={!code.trim() || busy}>
            {busy ? systemText('正在添加…') : systemText('添加物料')}
          </button>
        </div>
      </form>
    </Modal>
  )
}
