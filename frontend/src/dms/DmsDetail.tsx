import { useEffect, useState } from 'react'
import { api } from '../api'
import { tr } from '../i18n'
import { Busy, Modal, Notice } from '../ui'
import { Changes, type Change } from './DmsImport'

type Entry = { revision: number; effective_on: string; filename: string; published_by: string }
type Material = {
  records: Record<string,string>[]
  history: Entry[]
  revision: number
  unit_cm3: string | null
  inferred: boolean[]
  changes: Change[]
}

export function useLibraryData<T>(path: string): { data?: T; error?: string } {
  const [result, setResult] = useState<{path: string; data?: T; error?: string}>()
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    api<T>(path, undefined, 'GET', undefined, controller.signal).then(data => {
      if (!controller.signal.aborted) setResult({path, data})
    }).catch(e => {
      if (!controller.signal.aborted) setResult({path, error: e.message})
    })
    return () => controller.abort()
  }, [path])
  return result?.path === path ? result : {}
}

const primary = ['DMS备件名称', '备件名称 英文', '适用车系', 'ABC类别', '备件分类', '备件类型', '单位', '最小包装数',
  '是否危险品', '是否包含电池', '包装后重量', '长(cm)', '宽(cm)', '高(cm)', '体积', '是否永久停用', '是否订购']
function Fields({data, keys}: {data: Record<string,string>; keys: string[]}) {
  return <dl className="dms-fields">{keys.map(k => <div key={k}>
    <dt>{k==='体积' ? tr('体积 (cm³)','Volume (cm³)') : k==='价格' ? tr('价格状态','Price status') : k}</dt>
    <dd>{data[k] || '—'}</dd>
  </div>)}</dl>
}

export default function DmsDetail({code, revision, close}: {code: string; revision: number; close: () => void}) {
  const [org, setOrg] = useState(0)
  const [selected, setSelected] = useState(revision)
  const path = (rev: number) => '/dms/item?code=' + encodeURIComponent(code) + '&revision=' + rev
  const first = useLibraryData<Material>(path(revision))
  const earlier = useLibraryData<Material>(selected === revision ? '' : path(selected))
  const {data, error} = selected === revision ? first : earlier
  const record = data?.records[org]
  const extra = record && Object.keys(record).filter(k => !primary.includes(k) && k !== '物料编码')
  const origin = data?.history[0]
  return <Modal title={code} wide onClose={close}>
    <div className="modal-body dms-detail">
      {first.data && <div className="dms-detail-controls">
        <label>{tr('变更记录','Revision history')}
          <select value={selected} onChange={e => {setSelected(Number(e.target.value));setOrg(0)}}>
            {first.data.history.map((h,i) => <option key={h.revision} value={i ? h.revision : revision}>
              V{h.revision} · {h.effective_on}
            </option>)}
          </select>
        </label>
        {data && data.records.length > 1 && <label>{tr('销售组织','Sales organization')}
          <select value={org} onChange={e => setOrg(Number(e.target.value))}>
            {data.records.map((r,i) => <option value={i} key={i}>{r['销售组织'] || '—'}</option>)}
          </select>
        </label>}
      </div>}
      {error ? <Notice message={error} tone="error"/> : !data || !record || !origin ? <Busy/> : <>
        <p className="dms-note">{origin.filename} · {origin.published_by}</p>
        {data.changes.length > 0 && <details open className="dms-samples">
          <summary>{tr('本版字段变化','Field changes')}</summary><Changes items={data.changes}/>
        </details>}
        <Fields data={record} keys={primary}/>
        {data.inferred[org] && <p className="dms-note">{tr('按长 × 宽 × 高计算的单件体积','Unit volume from dimensions')}　{data.unit_cm3} cm³</p>}
        {!!extra?.length && <details className="dms-samples">
          <summary>{tr('更多 DMS 字段','Additional DMS fields')}</summary>
          <Fields data={record} keys={extra}/>
        </details>}
      </>}
    </div>
  </Modal>
}
