import { useRef, useState } from 'react'
import { FileArchive, UploadCloud } from 'lucide-react'
import { api, fmt } from '../api'
import { tr } from '../i18n'
import { Modal, Notice } from '../ui'
import ReviewPendingLabel from '../ReviewPendingLabel'

export type Change = { org: string; field: string; before: string; after: string }
type Summary = {
  rows: number
  materials: number
  total: number
  added: number
  changed: number
  retained: number
  unchanged: number
  valid_volumes: number
  new_volumes: number
  effective_on: string
  filename: string
}
export type Edition = Summary & { revision: number; published_at: string; published_by: string }
type Preview = Summary & {
  token: string
  conflicts: string[]
  conflict_count: number
  samples: { code: string; name: string; changes: Change[] }[]
}

export function Changes({items}: {items: Change[]}) {
  return <div className="dms-changes">
    {items.map((c,i) => <div key={i}>
      <span>{c.org && c.org + ' · '}{c.field}</span><del>{c.before || '—'}</del>
      <span aria-hidden>→</span><strong>{c.after || '—'}</strong>
    </div>)}
  </div>
}

export default function DmsImport({onClose, onPublished}: {onClose: () => void; onPublished: (v: Edition) => void}) {
  const [file, setFile] = useState<File>()
  const [day, setDay] = useState('')
  const [error, setError] = useState('')
  const [review, setReview] = useState<Preview>()
  const [work, setWork] = useState<'read' | 'save'>()
  const [drag, setDrag] = useState(false)
  const key = useRef('')
  const lock = useRef(false)
  const empty = review && !review.added && !review.changed && !review.new_volumes

  async function processFile(chosen: File, date: string, publish?: Preview) {
    if (lock.current) return
    setError('')
    if (chosen.size > 64 * 1024 * 1024) {
      setError(tr('文件超过 64 MiB，请压缩后上传。','File exceeds 64 MiB. Upload a ZIP file.'))
      return
    }
    lock.current = true
    setWork(publish ? 'save' : 'read')
    const form = new FormData()
    form.append('file', chosen)
    if (date) form.append('effective_on', date)
    try {
      if (publish) {
        form.append('token', publish.token)
        const result = await api<Edition>('/dms/publish', form, 'POST', key.current)
        onPublished(result)
      } else {
        const data = await api<Preview>('/dms/preview', form)
        key.current = crypto.randomUUID()
        setReview(data)
        setDay(data.effective_on)
      }
    } catch (e: any) {
      if (e.status === 409) setReview(undefined)
      setError(e.message)
    } finally {
      lock.current = false
      setWork(undefined)
    }
  }
  function choose(next?: File) {
    if (!next || work) return
    const date = file ? '' : day
    setFile(next)
    setDay(date)
    setReview(undefined)
    void processFile(next, date)
  }
  return <Modal title={tr('导入 DMS 物料库','Import DMS materials')} wide onClose={onClose} closeDisabled={!!work}>
    <div className="modal-body dms-import">
      <label className={'dms-drop' + (drag ? ' dragging' : '')}
        onDragOver={e => { e.preventDefault(); setDrag(true) }}
        onDragLeave={() => setDrag(false)}
        onDrop={e => { e.preventDefault(); setDrag(false); choose(e.dataTransfer.files[0]) }}>
        {file ? <FileArchive size={23}/> : <UploadCloud size={25}/>}
        <span>
          <strong>{file?.name || tr('选择或拖入「欧洲海外物料 DMS 系统情况汇总」','Choose or drop the European DMS export')}</strong>
          <small>{file ? tr('点击更换文件','Choose another file') : tr('XLS、XLSX、CSV 或 ZIP · 64 MiB 以内，压缩包无需解压','XLS, XLSX, CSV or ZIP up to 64 MiB. No extraction needed.')}</small>
        </span>
        <input type="file" aria-label={tr('选择 DMS 文件','Choose DMS file')} disabled={!!work} accept=".zip,.csv,.xls,.xlsx"
          onChange={e => { choose(e.target.files?.[0]); e.target.value = '' }}/>
      </label>
      <div className="dms-date">
        <label>{tr('数据生效日','Effective date')}
          <input type="date" value={day} disabled={!!work} onChange={e => {setDay(e.target.value);setReview(undefined);setError('')}}/>
        </label>
        <span>{tr('默认读取文件名中的日期，可手动修正。','Defaults to the date in the filename. Adjust if needed.')}</span>
      </div>
      {error && <Notice message={error} tone="error"/>}
      {review && <>
        <div className="dms-metrics">
          {[[tr('新增','New'),review.added],[tr('修改','Changed'),review.changed],
            [tr('未变','Unchanged'),review.unchanged],[tr('未提供，保留','Retained'),review.retained]].map(([title,number])=>
              <div key={title}><span>{title}</span><b>{fmt(number)}</b></div>)}
        </div>
        <p>{tr(`共 ${fmt(review.rows)} 行，合并为 ${fmt(review.materials)} 个物料。其中 ${fmt(review.valid_volumes)} 个有有效体积，将更新 ${fmt(review.new_volumes)} 个。`,
          `${fmt(review.rows)} rows grouped into ${fmt(review.materials)} materials. ${fmt(review.valid_volumes)} valid volumes, ${fmt(review.new_volumes)} updates.`)}</p>
        {review.conflict_count > 0 && <Notice tone="error" message={tr(
          `有 ${review.conflict_count} 项与同日已有体积冲突，请核对 ${review.conflicts.join('、')}。`,
          `${review.conflict_count} same-day volume conflicts. Check ${review.conflicts.join(', ')}.`)}/>}
        {empty && !review.conflict_count && <Notice message={tr('与现行物料库一致，无需重复发布。','Already up to date. No need to publish again.')}/>}
        {!!review.samples.length && <details open={review.changed > 0} className="dms-samples">
          <summary>{tr('变更示例','Sample changes')}</summary>
          {review.samples.map(row => <div key={row.code}>
            <b>{row.code}</b> · {row.name} {!row.changes.length && <span>{tr('新增','New')}</span>}
            <Changes items={row.changes}/>
          </div>)}
        </details>}
      </>}
      <p className="dms-note">{tr('发布后更新物料资料和方量统计。仓库审核参数、V4 价格及审核结论保持不变。',
        'Updates material data and packing volumes. Warehouse parameters, V4 prices and review decisions stay unchanged.')}</p>
      <div className="modal-actions">
        <button type="button" className="secondary" disabled={!!work} onClick={onClose}>{tr('取消','Cancel')}</button>
        <button type="button" className="primary" aria-busy={!!work} disabled={!file || !!work || empty || !!review?.conflict_count}
          onClick={() => file && processFile(file,day,review)}>
          <ReviewPendingLabel busy={!!work} waiting={work==='save'?tr('正在发布…','Publishing…'):tr('正在比对…','Comparing…')}>
            {review?tr('确认发布','Publish changes'):tr('预览导入','Preview import')}
          </ReviewPendingLabel>
        </button>
      </div>
    </div>
  </Modal>
}
