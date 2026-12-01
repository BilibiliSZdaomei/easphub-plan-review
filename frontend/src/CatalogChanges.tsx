import {Fragment,useEffect,useState} from 'react'
import {ChevronLeft,ChevronRight} from 'lucide-react'
import {api} from './api'
import {columnLabel,endpoint,kinds,listName,type Kind,type Values} from './catalogFields'
import {tr,systemText} from './i18n'
import {Busy,Notice} from './ui'

const changes=['added','updated','removed'] as const
type Change = typeof changes[number]
export type ChangeCounts = Record<Change,number> & {before:number;after:number}
type ChangedRow = {id:string;line:number;code:Values[string];description:Values[string];fields:{
  column:string;before:Values[string];after:Values[string]
}[]}
export type ChangeGroups = Record<Change,ChangedRow[]>
type Source = {changes:ChangeGroups} | {draftId:string;revision:number}
const changeLabel = (change:Change) => ({added:tr('新增','Added'),updated:tr('修改','Updated'),removed:tr('移除','Removed')})[change]
const pageSize=25

export function CatalogChanges({sheets,source,onStale}:{sheets:Partial<Record<Kind,ChangeCounts>>;source:Source;onStale:(stale:boolean)=>void}){
  const [selected,setSelected]=useState<{kind:Kind;change:Change}|null>(null)
  const importing='changes' in source
  const headers=[tr('清单','List'),importing?tr('导入前','Before import'):tr('发布前','Before publication'),
    importing?tr('导入后','After import'):tr('发布后','After publication'),...changes.map(changeLabel)]
  return <section className="catalog-changes">
    <div className="catalog-scroll"><table className="catalog-table catalog-change-summary">
      <thead><tr>{headers.map(c=><th key={c} scope="col">{c}</th>)}</tr></thead><tbody>
      {kinds.map(kind=>{
        const counts=sheets[kind]
        if(!counts)return null
        return <tr key={kind}><th scope="row">{listName(kind)}</th><td>{counts.before}</td><td>{counts.after}</td>
          {changes.map(change=>{
            const active=selected?.kind===kind&&selected.change===change
            return <td key={change}>{counts[change]?<button type="button" className="text-button"
              aria-label={listName(kind)+' · '+changeLabel(change)+' '+counts[change]} aria-expanded={active}
              onClick={()=>setSelected(active?null:{kind,change})}>{counts[change]}</button>:0}</td>
          })}</tr>
      })}</tbody></table></div>
    {selected&&<ChangeDetails key={selected.kind+selected.change} {...selected} total={sheets[selected.kind]![selected.change]} source={source} onStale={onStale}/>}
  </section>
}

function showValue(value:Values[string]){
  if(value===null||value==='')return <span className="muted">{tr('空','Blank')}</span>
  if(typeof value==='boolean')return value?'TRUE':'FALSE'
  return String(value)
}

function ChangeDetails({kind,change,source,total,onStale}:{kind:Kind;change:Change;source:Source;total:number;onStale:(stale:boolean)=>void}){
  const [page,setPage]=useState(1),[retry,setRetry]=useState(0)
  const [response,setResponse]=useState<{page:number;rows:ChangedRow[]}|null>(null)
  const [error,setError]=useState(''),[stale,setStale]=useState(false)
  const draftId='draftId' in source?source.draftId:'',revision='revision' in source?source.revision:0
  useEffect(()=>{
    if(!draftId)return
    const request=new AbortController()
    setError('');setResponse(null)
    const params=new URLSearchParams({revision:String(revision),change,page:String(page),page_size:String(pageSize)})
    api<{page:number;rows:ChangedRow[]}>(endpoint(draftId)+'/impact/'+kind+'?'+params,undefined,'GET',undefined,request.signal)
      .then(result=>{if(!request.signal.aborted)setResponse(result)})
      .catch(e=>{if(!request.signal.aborted){
        setError(e.message)
        if(e.status===409||e.status===404){setStale(true);onStale(true)}
      }})
    return ()=>request.abort()
  },[draftId,revision,change,kind,page,retry,onStale])
  const start=(page-1)*pageSize, end=Math.min(start+pageSize,total), last=Math.max(1,Math.ceil(total/pageSize))
  const rows='changes' in source?source.changes[change].slice(start,end):response?.page===page?response.rows:null
  const title=listName(kind)+' · '+changeLabel(change)
  return <section className="catalog-change-detail" aria-label={title}>
    <h3>{title} <small>{total}</small></h3>
    {error?<><Notice tone="error" message={error}/>{!stale&&<button type="button" className="text-button" onClick={()=>setRetry(n=>n+1)}>{tr('重试','Retry')}</button>}</>:!rows?<Busy/>:
      <div className="catalog-scroll"><table className="catalog-table"><thead><tr>
        <th scope="col">{change==='removed'?tr('原清单行','Previous row'):tr('新清单行','New row')}</th>
        {kind!=='maintenance'&&<th scope="col">{systemText('物料号')}</th>}<th scope="col">{systemText('备件描述')}</th>
        {change==='updated'&&<><th scope="col">{tr('修改字段','Field')}</th><th scope="col">{tr('修改前','Previous value')}</th><th scope="col">{tr('修改后','New value')}</th></>}
      </tr></thead><tbody>{rows.map(row=>{
        const fields=change==='updated'?row.fields:[null]
        return <Fragment key={row.id}>{fields.map((field,i)=><tr key={field?.column||row.id}>
          {i===0&&<><td rowSpan={fields.length}>{row.line}</td>{kind!=='maintenance'&&<td rowSpan={fields.length}>{showValue(row.code)}</td>}
            <td rowSpan={fields.length}>{showValue(row.description)}</td></>}
          {field&&<><td>{columnLabel(field.column)}</td>{[field.before,field.after].map((value,index)=><td key={index}>
            {typeof value==='string'&&typeof field.before!==typeof field.after&&String(field.before)===String(field.after)?JSON.stringify(value):showValue(value)}
          </td>)}</>}
        </tr>)}</Fragment>
      })}</tbody></table></div>}
    {last>1&&<div className="catalog-pagination"><span>{start+1}–{end} / {total}</span>
      <button type="button" className="icon-button" disabled={page<=1||stale} aria-label={tr('差异上一页','Previous changes page')} onClick={()=>setPage(page-1)}><ChevronLeft size={16}/></button>
      <span>{page} / {last}</span><button type="button" className="icon-button" disabled={page>=last||stale} aria-label={tr('差异下一页','Next changes page')} onClick={()=>setPage(page+1)}><ChevronRight size={16}/></button>
    </div>}
  </section>
}
