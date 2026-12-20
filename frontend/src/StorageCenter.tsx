import { useEffect, useState } from 'react'
import { RefreshCw, ShieldCheck } from 'lucide-react'
import { api } from './api'
import { tr } from './i18n'
import { Modal, Notice } from './ui'
import './storage-center.css'

type Action = 'clean' | 'pause' | 'resume'
type Log = { at: string; actor: string; mode: Action | 'auto' | 'preview'; removed: number; released: number; converted: number }
type Group = 'failed' | 'pending' | 'export' | 'protected'
type Report = {
  disk: { total: number; free: number; percent: number; level: 'ok' | 'warning' | 'critical' | 'stop'; server: boolean }
  categories: Record<Group, { size: number; count: number; due: number }>
  ttl: Record<Exclude<Group, 'protected'>, number>
  files_bytes: number; saved_bytes: number; logical_bytes: number; database_bytes: number | null
  reclaimable: number; eligible: number; batch_bytes: number; batch_count: number; token: string
  invalid: number; unknown: number; unknown_bytes: number; fault: string | null
  enabled: boolean; auto_after: string | null; last_check: string | null; history: Log[]
  backup: { count: number; bytes: number; verified_at: number; keep: number; copied: number } | null
}

function size(bytes: number) {
  const scale = bytes > 0 ? Math.min(4, Math.floor(Math.log(bytes) / Math.log(1024))) : 0
  return Number((bytes / 1024 ** scale).toFixed(2)) + ' ' + ['B', 'KiB', 'MiB', 'GiB', 'TiB'][scale]
}
const date = (value: string | number) => new Date(value).toLocaleString(undefined, { hour12: false })

export default function StorageCenter() {
  const [data, setData] = useState<Report>()
  const [busy, setBusy] = useState(false)
  const [action, setAction] = useState<Action>()
  const [error, setError] = useState('')
  const [feedback, setFeedback] = useState('')
  const labels = {
    clean: tr('手动清理', 'Manual cleanup'), pause: tr('暂停自动清理', 'Pause cleanup'),
    resume: tr('启用自动清理', 'Enable cleanup'), preview: tr('首次巡检', 'Initial check'), auto: tr('自动清理', 'Automatic cleanup'),
  }
  async function load(mode?: Action) {
    setBusy(true)
    setFeedback('')
    setError('')
    if (mode) {
      try {
        const result = await api<Log>('/admin/storage', { mode, confirmed: true, token: mode === 'clean' ? data?.token : undefined })
        setFeedback(mode === 'clean'
          ? tr('已清理 ' + result.removed + ' 份，释放 ' + size(result.released), 'Removed ' + result.removed + ', freed ' + size(result.released))
          : tr('设置已保存', 'Settings saved'))
      } catch (e: any) { setError(e.message) }
      setAction(undefined)
    }
    try { setData(await api<Report>('/admin/storage')) }
    catch (e: any) { setData(undefined); setError(e.message) }
    finally { setBusy(false) }
  }
  useEffect(() => { void load() }, [])
  const disk = data?.disk
  const backup = data?.backup
  const levels = { ok: tr('正常', 'Normal'), warning: tr('预警', 'Warning'), critical: tr('空间紧张', 'Low space'), stop: tr('已暂停新上传和导出', 'Uploads and exports paused') }
  const groups: [Group, string][] = [
    ['failed', tr('检查失败', 'Failed uploads')], ['pending', tr('未确认导入', 'Unconfirmed uploads')],
    ['export', tr('可重新生成的导出', 'Reproducible exports')], ['protected', tr('受保护文件', 'Protected files')],
  ]
  return <div className="storage-center">
    <div className="page-heading"><h1>{tr('存储管理', 'Storage')}</h1>
      <button className="secondary" disabled={busy} onClick={() => load()}><RefreshCw size={15}/>{busy ? tr('正在处理…', 'Working…') : tr('刷新', 'Refresh')}</button>
    </div>
    {error && <Notice message={error} tone="error"/>}
    {feedback && <p role="status">{feedback}</p>}
    {data && disk && <>
      {(data.invalid > 0 || data.fault) && <Notice tone="error" message={tr('上次维护失败或文件清单异常，请检查后台日志后再清理。', 'Maintenance or integrity check failed. Review server logs before cleanup.')}/>}
      <section className="panel sc-space">
        <div className="sc-row"><h2>{tr('数据盘', 'Data volume')} · {disk.percent}%</h2>
          <strong data-level={disk.level}>{levels[disk.level]}</strong></div>
        <div className="sc-meter" data-level={disk.level}><div style={{width: disk.percent + '%'}}/></div>
        <div className="sc-row"><span>{tr('剩余', 'Free')} {size(disk.free)} / {size(disk.total)}</span>
          <span>{tr('70% 预警，85% 紧张。', 'Warning at 70%, low at 85%. ')}
            {disk.server ? tr('达到 90% 或剩余不足 1 GiB 时暂停新上传和导出。', 'Pause uploads and exports at 90% or below 1 GiB free.')
            : tr('本机剩余不足 1 GiB 时暂停新上传和导出。', 'Local mode pauses uploads and exports below 1 GiB free.')}</span></div>
        <div className="sc-stats">
          <div>{tr('文件实际占用', 'Files on disk')}<strong>{size(data.files_bytes)}</strong></div>
          <div>{tr('共享分块已节省', 'Deduplication savings')}<strong>{size(data.saved_bytes)}</strong></div>
          <div>{tr('到期文件', 'Expired files')}<strong>{data.eligible}</strong></div>
          <div>{tr('预计可释放', 'Reclaimable')}<strong>{size(data.reclaimable)}</strong></div>
        </div>
      </section>
      <section className="panel sc-space">
        <div className="sc-row"><h2>{tr('临时文件', 'Temporary files')}</h2>
          <div className="actions">
            <button className="secondary" disabled={busy} onClick={() => setAction(data.enabled ? 'pause' : 'resume')}>{data.enabled ? labels.pause : labels.resume}</button>
            <button className="primary" disabled={busy || !data.batch_count} onClick={() => setAction('clean')}>{tr('清理到期文件', 'Clean expired files')}</button>
          </div></div>
        <p>{!data.enabled ? tr('自动清理已暂停', 'Automatic cleanup paused')
          : data.auto_after && Date.parse(data.auto_after) > Date.now()
            ? tr('首次巡检后保留 24 小时，最早自动清理时间为 ', 'First cleanup after ') + date(data.auto_after)
            : tr('后台空闲时每小时检查，每批最多 100 份', 'Checked hourly when idle, up to 100 files per batch')}
          {data.last_check && ' · ' + tr('上次检查 ', 'Last checked ') + date(data.last_check)}</p>
        <div className="sc-scroll"><table><thead><tr><th>{tr('文件类型','Type')}</th><th>{tr('保留时间','Retention')}</th>
          <th>{tr('文件数','Files')}</th><th>{tr('原始大小','Original size')}</th><th>{tr('已到期','Expired')}</th></tr></thead>
          <tbody>{groups.map(([key, title]) => {
            const row = data.categories[key]
            return <tr key={key}><td>{title}</td><td>{key === 'protected' ? tr('不自动清理','Keep') :
              key === 'export' ? data.ttl[key]/24 + tr(' 天',' days') : data.ttl[key] + tr(' 小时',' hours')}</td>
              <td>{row.count}</td><td>{size(row.size)}</td><td>{key === 'protected' ? '—' : row.due}</td></tr>
          })}</tbody></table></div>
        <p className="sc-note"><ShieldCheck size={16}/>{tr('保留已确认的原件、历史版本、数据快照和处理中任务。共享内容仅在最后一份引用到期后释放。', 'Confirmed originals, versions, snapshots and active jobs are protected. Shared blocks stay until the last reference expires.')}</p>
        {data.unknown > 0 && <p>{tr('归属待核实，已跳过 ', 'Unknown entries skipped ')}{data.unknown} · {size(data.unknown_bytes)}</p>}
      </section>
      <section className="panel sc-space"><h2>{tr('维护记录', 'Maintenance log')}</h2>
        {data.history.length > 0 ? <div className="sc-scroll"><table><thead><tr>
          <th>{tr('时间','Time')}</th><th>{tr('操作人','By')}</th><th>{tr('操作','Action')}</th>
          <th>{tr('清理份数','Removed')}</th><th>{tr('原件去重份数','Converted')}</th><th>{tr('释放空间','Freed')}</th></tr></thead>
          <tbody>{data.history.map((item, index) => <tr key={index}><td>{date(item.at)}</td><td>{item.actor === 'worker' ? tr('系统','System') : item.actor}</td>
            <td>{labels[item.mode]}</td><td>{item.removed}</td><td>{item.converted}</td><td>{size(item.released)}</td></tr>)}</tbody></table></div>
          : <p>{tr('暂无维护记录', 'No maintenance recorded')}</p>}
        <p>{tr('文件占用不含数据库和升级备份。', 'File totals exclude the database and upgrade backups. ')}
          {data.database_bytes != null && 'SQLite ' + size(data.database_bytes) + ' · '}
          {backup ? tr('上次升级备份统计 ', 'Backup report ') + date(backup.verified_at*1000) + ' · ' + backup.count + tr(' 份，',' backups, ') + size(backup.bytes)
            : tr('暂无升级备份统计', 'No upgrade backup report')}</p>
      </section>
      {action && <Modal title={action === 'clean' ? tr('确认清理到期文件', 'Confirm cleanup') : labels[action]} closeDisabled={busy} onClose={() => setAction(undefined)}>
        <div className="modal-body">
          {action === 'clean' ? <><strong>{tr('本批清理 ', 'Remove ')}{data.batch_count}{tr(' 份，预计释放 ', ' files, freeing ')}{size(data.batch_bytes)}</strong>
            <p>{tr('清理后无法撤销。过期的检查文件需重新上传，过期的导出需重新生成。', 'This cannot be undone. Expired uploads must be uploaded again and exports regenerated.')}</p></>
            : <p>{action === 'pause' ? tr('暂停后台回收和原件去重，仍可手动清理到期文件。', 'Pause background cleanup and migration. Manual cleanup stays available.')
            : tr('后台将按上面的保留时间清理到期文件，并校验旧原件后去重。', 'Apply the retention periods above and deduplicate verified originals.')}</p>}
          <div className="modal-actions"><button className="secondary" disabled={busy} onClick={() => setAction(undefined)}>{tr('取消','Cancel')}</button>
            <button className="primary" disabled={busy} onClick={() => load(action)}>{busy ? tr('正在处理…','Working…') : tr('确认','Confirm')}</button></div>
        </div>
      </Modal>}
    </>}
  </div>
}
