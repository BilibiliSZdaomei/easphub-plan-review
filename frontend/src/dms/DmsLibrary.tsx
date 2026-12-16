import { useEffect, useState } from 'react'
import { ChevronRight, FileArchive, History, Search, Upload, X } from 'lucide-react'
import type { Notify } from '../ActionFeedback'
import { fmt, formatReviewTime } from '../api'
import { tr } from '../i18n'
import PageNavigator from '../PageNavigator'
import { Busy, Empty, Modal, Notice } from '../ui'
import DmsDetail, { useLibraryData } from './DmsDetail'
import DmsImport, { type Edition } from './DmsImport'
import './dms.css'

type Material = {
  code: string; name: string; series: string; grade: string; hazard: string
  unit_cm3: string | null; organizations: number; revision: number; added: boolean
}
type Result = {items: Material[]; total: number; page_size: number}
type Versions = {can_publish: boolean; items: Edition[]}

function HistoryList({versions, active, select, close}: {
  versions: Edition[]; active: number; select: (revision: number) => void; close: () => void
}) {
  return <Modal title={tr('物料库版本记录', 'Library history')} wide onClose={close}>
    <div className="modal-body dms-history">
      {versions.map(v => <button key={v.revision} type="button" onClick={()=>select(v.revision)} aria-pressed={v.revision===active}>
        <span className="dms-version">V{v.revision}</span>
        <span>
          <b>{v.effective_on} · {fmt(v.total)} {tr('项','materials')}</b>
          <span>{v.filename}</span>
          <small>{v.published_by} · {formatReviewTime(v.published_at)}</small>
          <span>{tr(`新增 ${fmt(v.added)} · 修改 ${fmt(v.changed)} · 未变 ${fmt(v.unchanged)} · 保留 ${fmt(v.retained)}`,
            `New ${fmt(v.added)} · Changed ${fmt(v.changed)} · Unchanged ${fmt(v.unchanged)} · Retained ${fmt(v.retained)}`)}</span>
        </span>
        <ChevronRight size={16}/>
      </button>)}
    </div>
  </Modal>
}

function MaterialList({edition, latest, onHistory, onLatest}: {
  edition: Edition; latest: boolean; onHistory: () => void; onLatest: () => void
}) {
  const [term, setTerm] = useState('')
  const [q, setQuery] = useState('')
  const [view, setView] = useState('all')
  const [page, setPage] = useState(1)
  const [code, setCode] = useState('')
  useEffect(() => {
    const timer = setTimeout(() => {setPage(1);setQuery(term.trim())}, 240)
    return () => clearTimeout(timer)
  }, [term])
  const path = '/dms/items?' + new URLSearchParams({revision:String(edition.revision), q, page:String(page), view})
  const {data,error} = useLibraryData<Result>(path)
  const pages = data ? Math.max(1, Math.ceil(data.total/data.page_size)) : 1
  return <section className="panel dms-catalog">
    <header>
      <div className="dms-source">
        <span className="dms-version">V{edition.revision}</span>
        <div><h2>{latest ? tr('欧洲物料库','European material library') : tr('历史版本','Past version')}
          <small>{fmt(edition.total)} {tr('项','items')}</small></h2>
          <span title={edition.filename}>{tr('生效日','Effective')} {edition.effective_on} · {edition.filename}</span>
        </div>
      </div>
      <div className="actions">
        {!latest && <button className="text-button" onClick={onLatest}>{tr('回到现行版','Latest version')}</button>}
        <button className="secondary compact" onClick={onHistory}><History size={15}/>{tr('版本记录','History')}</button>
      </div>
    </header>
    <div className="dms-tools">
      <div className="dms-search">
        <Search size={16}/>
        <input value={term} type="search" maxLength={255} aria-label={tr('搜索 DMS 物料','Search DMS materials')}
          placeholder={tr('物料号、备件名称或适用车系','Material, name or series')} onChange={e=>setTerm(e.target.value)}/>
        {term && <button aria-label={tr('清除搜索','Clear search')} onClick={()=>setTerm('')}><X size={15}/></button>}
      </div>
      <select aria-label={tr('筛选 DMS 物料','Filter DMS materials')} value={view} onChange={e=>{setView(e.target.value);setPage(1)}}>
        <option value="all">{tr('全部物料','All materials')}</option>
        <option value="added">{tr('本版新增','New in version')} · {fmt(edition.added)}</option>
        <option value="changed">{tr('本版修改','Changed in version')} · {fmt(edition.changed)}</option>
        <option value="missing">{tr('缺包装体积','Missing volume')}</option>
        <option value="dangerous">{tr('危险品','Dangerous goods')}</option>
      </select>
      {data && <span className="dms-tally">{fmt(data.total)} {tr('项','matches')}</span>}
      <PageNavigator page={page} pages={pages} disabled={!data} onPage={setPage}/>
    </div>
    {error ? <Notice message={error} tone="error"/> : !data ? <Busy/> : !data.total ?
      <Empty title={tr('未找到匹配物料','No matching materials')}>
        <button className="text-button" onClick={()=>{setTerm('');setView('all');setPage(1)}}>{tr('清除筛选','Clear filters')}</button>
      </Empty> :
      <div className="dms-table">
        <table>
          <thead><tr>
            <th>{tr('物料编码','Material code')}</th><th>{tr('DMS 备件名称','DMS part name')}</th>
            <th>{tr('适用车系','Series')}</th><th>ABC</th><th>{tr('危险品','Hazardous')}</th>
            <th>{tr('单件体积 (cm³)','Volume (cm³)')}</th><th>{tr('销售组织','Sales orgs')}</th><th/>
          </tr></thead>
          <tbody>{data.items.map(m=><tr key={m.code} onClick={()=>setCode(m.code)}>
            <td><button type="button" title={m.code} onClick={e=>{e.stopPropagation();setCode(m.code)}}>{m.code}</button></td>
            <td title={m.name}>{m.name}</td>
            <td title={m.series}>{m.series || '—'}</td><td>{m.grade || '—'}</td>
            <td><span className={m.hazard==='是'?'dms-alert':''}>{m.hazard || '—'}</span></td>
            <td>{m.unit_cm3 ? fmt(m.unit_cm3) : <span className="dms-missing">{tr('缺体积','Missing')}</span>}</td>
            <td>{m.organizations || '—'}</td><td><ChevronRight size={14}/></td>
          </tr>)}</tbody>
        </table>
      </div>}
    {code && <DmsDetail code={code} revision={edition.revision} close={()=>setCode('')}/>}
  </section>
}

export default function DmsLibrary({notify}: {notify: Notify}) {
  const [refresh,setRefresh] = useState(0)
  const [importing,setImporting] = useState(false)
  const [history,setHistory] = useState(false)
  const [revision,setRevision] = useState(0)
  const {data,error} = useLibraryData<Versions>('/dms/editions?refresh='+refresh)
  if(error) return <><Notice message={error} tone="error"/><button className="text-button" onClick={()=>setRefresh(x=>x+1)}>{tr('重新加载','Retry')}</button></>
  if(!data) return <Busy/>
  const current = data.items[0]
  const active = data.items.find(v=>v.revision===revision) || current
  const action = data.can_publish ?
    <button className="primary" onClick={()=>setImporting(true)}><Upload size={16}/>{tr('导入 DMS','Import DMS')}</button> :
    <span className="dms-note">{tr('发布需全部欧洲仓库权限','Publishing requires access to all European warehouses.')}</span>
  return <div className="dms-library">
    {!current ? <section className="panel dms-start">
      <FileArchive size={32}/>
      <h2>{tr('导入第一份欧洲物料库','Import the first European material library')}</h2>
      <p>{tr('使用「欧洲海外物料 DMS 系统情况汇总」压缩包，预览后再发布。','Upload the European DMS export and preview changes before publishing.')}</p>
      {action}
    </section> : <>
      <div className="dms-summary">
        <span>{tr('现行版','Current')} V{current.revision} · {tr('最近发布','Published')} {formatReviewTime(current.published_at)} · {current.published_by}</span>
        {action}
      </div>
      <MaterialList key={active.revision} edition={active} latest={active===current} onHistory={()=>setHistory(true)} onLatest={()=>setRevision(0)}/>
    </>}
    {history&&<HistoryList versions={data.items} active={active.revision} close={()=>setHistory(false)}
      select={r=>{setRevision(r);setHistory(false)}}/>}
    {importing&&<DmsImport onClose={()=>setImporting(false)} onPublished={v=>{
      setImporting(false);setRevision(0);setRefresh(n=>n+1)
      notify(tr(`已发布物料库 V${v.revision}，新增 ${fmt(v.added)} 项，修改 ${fmt(v.changed)} 项`,
        `Published V${v.revision}. ${fmt(v.added)} added, ${fmt(v.changed)} changed.`))
    }}/>}
  </div>
}
