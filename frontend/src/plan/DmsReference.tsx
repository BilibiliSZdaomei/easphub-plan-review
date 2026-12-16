import { useEffect, useState } from 'react'
import { ChevronDown, Package } from 'lucide-react'
import { api, fmt } from '../api'
import { tr } from '../i18n'
import { Busy, Notice } from '../ui'
import './dms-reference.css'

type Evidence = {
  matched: boolean
  as_of: string
  effective_on: string
  revision: number
  unit_cm3: string | null
  records: Record<string, string>[]
}

export default function DmsReference({version, rowId}: {version: string; rowId: string}) {
  const [open, setOpen] = useState(false)
  const [data, setData] = useState<Evidence>()
  const [error, setError] = useState('')
  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    setError('')
    setData(undefined)
    api<Evidence>(`/versions/${version}/items/${rowId}/dms`, undefined, 'GET', undefined, controller.signal)
      .then(value => { if (!controller.signal.aborted) setData(value) })
      .catch(e => { if (!controller.signal.aborted) setError(e.message) })
    return () => controller.abort()
  }, [version, rowId, open])
  return (
    <details className="part-service dms-reference" onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>
        <Package size={16}/>{tr('DMS 物料资料', 'DMS material data')}
        <span>{data?.matched ? data.effective_on : tr('查阅', 'Reference')}</span><ChevronDown size={15}/>
      </summary>
      {open && (error ? <Notice message={error} tone="error"/> : !data ? <Busy/> : !data.matched ?
        <p>{tr(`截至 ${data.as_of}，没有匹配的物料资料。`, `No matching record as of ${data.as_of}.`)}</p> :
        <>
          <p>{tr(`取自 DMS 第 ${data.revision} 版，仅供核对。审核结论沿用本计划的标准。`,
            `DMS version ${data.revision} for reference. The plan's own standard governs review.`)}</p>
          {data.records.map((row, i) => <dl key={i}>
            {Object.entries(row).map(([label, value]) =>
              <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
            <div><dt>{tr('单件体积','Unit volume')}</dt><dd>{data.unit_cm3 ? fmt(data.unit_cm3) + ' cm³' : '—'}</dd></div>
          </dl>)}
        </>
      )}
    </details>
  )
}
