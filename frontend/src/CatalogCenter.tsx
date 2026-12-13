import {useCallback, useContext, useEffect, useRef, useState} from 'react'
import {ArrowLeft, ChevronLeft, ChevronRight, Download, FilePenLine, Pencil, Plus, Search, Trash2, Upload} from 'lucide-react'
import {api, BASE} from './api'
import {tr, systemText, getLanguage, warehouseName} from './i18n'
import {Busy, Empty, Modal, Notice} from './ui'
import {usesOpenOrders} from './stockBasis'
import WarehouseLabel, {WarehouseCatalog} from './WarehouseLabel'
import RemovalDialog from './RemovalDialog'
import ReviewPendingLabel from './ReviewPendingLabel'
import {kinds,listName,columnLabel as label,endpoint,type Kind,type Counts,type Values,type Entry} from './catalogFields'
import {CatalogRows,emptyPosition,type ListPosition} from './CatalogRows'
import {CatalogChanges,type ChangeCounts,type ChangeGroups} from './CatalogChanges'
import './catalog-center.css'

type Page = {revision:number;columns:string[];rows:Entry[];total:number;matched:number;page:number;page_size:number}
type Rule = {id:string;name:string;state:string;active:boolean;scope:string;scope_code:string;revision:number;
  created_at:string;published_at?:string;package:{v3_revision?:string};catalog_draft:boolean;catalog_source_id?:string;can_edit_scope:boolean;staleDraft?:boolean}
type Preview = {revision:number;sha256:string;total:number;added:number;updated:number;removed:number;changes:ChangeGroups}
import {RuleCoverage,type ScopeEffect} from './RuleCoverage'
type Impact = {coverage?:ScopeEffect[];revision:number;rows:number;changed:number;warehouses:string[];can_publish:boolean;preview_token:string;missing_sheets?:Kind[];
  sheets:Record<Kind,ChangeCounts>;
  examples:{material_code:string;material_name:string;before:string;after:string}[]}
type Dialog = {action:'edit';row?:Entry} | {action:'delete';row:Entry} | {action:'import'} | {action:'publish'}
const size = 50
const status = (r:Rule) => r.staleDraft?tr('过期草稿','Outdated draft'):r.state==='DRAFT'?systemText('草稿'):r.active?systemText('当前使用'):r.state==='DISABLED'?tr('已禁用','Disabled'):systemText('历史版本')
const stateRank = (r:Rule) => r.active&&r.state==='PUBLISHED'?0:r.state==='DRAFT'?1:2

export default function CatalogCenter({notify,onDirty}:{notify:(value:string)=>void;onDirty:(value:boolean)=>void}){
  const warehouses=useContext(WarehouseCatalog)
  const scopeText=(r:Rule)=>r.scope==='WAREHOUSE'?warehouseName(warehouses.find(w=>w.code===r.scope_code)?.name||r.scope_code):r.scope==='MARKET'?r.scope_code:systemText('欧洲通用')
  const [rules,setRules]=useState<Rule[]|null>(null),[selection,setSelection]=useState('')
  const [kind,setKind]=useState<Kind>('maintenance'),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  const [reload,setReload]=useState(0)
  const [discard,setDiscard]=useState<Rule|null>(null)
  const returnScope=useRef<Rule|null>(null)
  const setRevision=useCallback((id:string,revision:number)=>{
    setRules(previous=>previous?.map(r=>r.id===id&&r.revision<revision?{...r,revision}:r)??null)
  },[])
  useEffect(()=>{
    const request=new AbortController()
    setError('')
    api<{items:Rule[]}>('/rules',undefined,'GET',undefined,request.signal).then(result=>{
      const activeIds=new Set(result.items.filter(r=>r.active&&r.state==='PUBLISHED').map(r=>r.id))
      const visible=result.items.filter(r=>usesOpenOrders(r.package)&&(r.state==='PUBLISHED'||(r.state==='DISABLED'&&r.published_at)||(r.state==='DRAFT'&&r.catalog_draft)))
        .map(r=>({...r,staleDraft:r.catalog_draft&&!activeIds.has(r.catalog_source_id||'')})).sort((a,b)=>stateRank(a)-stateRank(b))
      setRules(visible)
      const returned=returnScope.current
      returnScope.current=null
      const active=returned&&visible.find(r=>r.active&&r.scope===returned.scope&&r.scope_code===returned.scope_code)
      setSelection(id=>active?.id||(visible.some(r=>r.id===id)?id:visible[0]?.id||''))
    }).catch(e=>{if(!request.signal.aborted)setError(e.message)})
    return ()=>request.abort()
  },[reload])
  const rule=rules?.find(r=>r.id===selection)
  function selectResult(next:Rule){
    setRules(previous=>[next,...(previous||[]).filter(r=>r.id!==next.id)])
    setSelection(next.id);setReload(n=>n+1)
  }
  async function draft(){
    if(!rule||busy)return
    setBusy(true);setError('')
    try{const next=await api<Rule>(endpoint(rule.id)+'/draft',{})
      selectResult({...next,catalog_draft:true,catalog_source_id:rule.id,can_edit_scope:rule.can_edit_scope})}
    catch(e:any){setError(e.message)}
    finally{setBusy(false)}
  }
  function leave(d:Rule,removed:boolean){
    returnScope.current=d
    if(removed)setRules(previous=>previous?.filter(r=>r.id!==d.id)??null)
    const active=rules?.find(r=>r.active&&r.scope===d.scope&&r.scope_code===d.scope_code)
    setSelection(active?.id||d.catalog_source_id||'')
    setDiscard(null);setReload(n=>n+1)
  }
  async function exitMaintenance(){
    if(!rule||busy)return
    setError('')
    if(rule.revision!==1||!rule.can_edit_scope||rule.staleDraft){
      leave(rule,false);notify(tr('已退出维护，草稿已保留','Exited editing. The draft is saved.'));return
    }
    setBusy(true)
    try{
      await api(endpoint(rule.id)+'/draft',{revision:1},'DELETE')
      leave(rule,true);notify(tr('已取消维护','Editing cancelled'))
    }catch(e:any){
      if([404,409].includes(e.status)){
        leave(rule,false);notify(tr('已退出维护，清单状态已更新','Exited editing. The lists have been refreshed.'))
      }else setError(e.message)
    }finally{setBusy(false)}
  }
  const existingDraft=rules?.some(r=>r.catalog_source_id===rule?.id&&r.catalog_draft)
  return <div className="catalog-center">
    <div className="page-heading"><h1>{tr('分类清单','Classification lists')}</h1></div>
    {error&&<><Notice tone="error" message={error}/><button className="text-button" onClick={()=>setReload(n=>n+1)}>{tr('重新加载','Reload')}</button></>}
    {!rules?!error&&<Busy/>:!rule?<section className="panel"><Empty title={tr('暂无可查看的 1130 标准','No V3-1130 standards available')}/></section>:<>
      <div className="catalog-standard">
        <label>{systemText('审核标准')}<select value={rule.id} disabled={busy} onChange={e=>{returnScope.current=null;setSelection(e.target.value)}}>
          {rules.map(r=><option key={r.id} value={r.id}>{r.name} · {scopeText(r)} · {status(r)} · {new Date(r.published_at||r.created_at).toLocaleString(getLanguage(),{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})}</option>)}
        </select></label>
        {rule.active&&rule.state==='PUBLISHED'&&rule.can_edit_scope&&<button className="secondary" disabled={busy} onClick={draft}><FilePenLine size={16}/>{existingDraft?tr('继续维护','Resume editing'):tr('维护清单','Edit lists')}</button>}
        {rule.catalog_draft&&<div className="catalog-edit-actions">
          <button className="secondary" disabled={busy} onClick={exitMaintenance}><ArrowLeft size={16}/>{tr('退出维护','Exit editing')}</button>
          {rule.can_edit_scope&&<button className="text-button removal-link" disabled={busy} onClick={()=>setDiscard(rule)}>{tr('丢弃草稿','Discard draft')}</button>}
        </div>}
      </div>
      {rule.staleDraft&&<Notice raw message={tr('基础标准已更新，这份草稿可查看或丢弃。','The base standard has changed. You can view or discard this draft.')}/>}
      <Lists key={rule.active||(rule.catalog_draft&&!rule.staleDraft)?JSON.stringify([rule.scope,rule.scope_code]):rule.id} rule={rule} kind={kind} onKind={setKind} notify={notify} onDirty={onDirty} onRevision={setRevision} onStale={()=>setReload(n=>n+1)} published={next=>{selectResult(next);notify(tr('分类清单已发布','Classification lists published'))}}/>
    </>}
    {discard&&<RemovalDialog title={tr('丢弃清单草稿','Discard list draft')} confirmLabel={tr('丢弃草稿','Discard draft')}
      close={()=>setDiscard(null)} refresh={()=>{setDiscard(null);setReload(n=>n+1)}} remove={async key=>{
        await api(endpoint(discard.id)+'/draft',{revision:discard.revision},'DELETE',key)
        leave(discard,true);notify(tr('清单草稿已丢弃','List draft discarded'))
      }}>
      <p><strong>{discard.name}</strong></p><p>{tr('将丢弃三张清单中所有尚未发布的修改，包括其他维护人员保存的修改。现行清单继续使用。','This discards unpublished changes to all three lists, including changes saved by other editors. The published lists stay in use.')}</p>
    </RemovalDialog>}
  </div>
}

function Lists({rule,kind,onKind,notify,onDirty,onStale,onRevision,published}:{rule:Rule;kind:Kind;onKind:(k:Kind)=>void;notify:(value:string)=>void;
  onDirty:(value:boolean)=>void;onStale:()=>void;onRevision:(id:string,n:number)=>void;published:(rule:Rule)=>void}){
  const [counts,setCounts]=useState<Counts|null>(null),[counter,setCounter]=useState(0)
  const positions=useRef<Partial<Record<Kind,ListPosition>>>({})
  const position=positions.current[kind]??(positions.current[kind]=emptyPosition())
  const [countError,setCountError]=useState('')
  useEffect(()=>{
    const task=new AbortController()
    setCountError('');setCounts(null)
    api<{counts:Counts;revision:number}>(endpoint(rule.id),undefined,'GET',undefined,task.signal).then(x=>{setCounts(x.counts);onRevision(rule.id,x.revision)}).catch(e=>{if(!task.signal.aborted)setCountError(e.message)})
    return ()=>task.abort()
  },[rule.id,rule.revision,counter,onRevision])
  return <section className="panel">
    <div className="catalog-tabs" aria-label={tr('分类清单','Classification lists')}>
      {kinds.map(k=><button type="button" aria-pressed={kind===k} key={k} onClick={()=>onKind(k)}>{listName(k)}{counts&&<span>{counts[k]}</span>}</button>)}
    </div>
    {countError&&<Notice tone="error" message={countError}/>}
    <ListTable key={rule.id+':'+kind} rule={rule} kind={kind} position={position} notify={notify} onDirty={onDirty} onStale={onStale} onChange={()=>setCounter(n=>n+1)} published={published}/>
  </section>
}

function ListTable({rule,kind,position,notify,onDirty,onChange,onStale,published}:{rule:Rule;kind:Kind;position:ListPosition;notify:(value:string)=>void;onDirty:(value:boolean)=>void;
  onChange:()=>void;onStale:()=>void;published:(rule:Rule)=>void}){
  const [query,setQuery]=useState(position.query),[page,setPage]=useState(position.page),[counter,setCounter]=useState(0)
  const [data,setData]=useState<Page|null>(null),[error,setError]=useState(''),[dialog,setDialog]=useState<Dialog|null>(null)
  const [clear,setClear]=useState<Page|null>(null)
  const [downloading,setDownloading]=useState<'all'|'filtered'|null>(null)
  const [exportIssue,setExportIssue]=useState<'error'|'changed'|null>(null)
  const writable=rule.catalog_draft&&rule.state==='DRAFT'&&rule.can_edit_scope&&!rule.staleDraft
  useEffect(()=>{
    const task=new AbortController()
    setData(null);setError('')
    const queryString=new URLSearchParams({q:query.trim(),page:String(page),page_size:String(size)})
    if(position.anchor)queryString.set('anchor_id',position.anchor)
    const timer=window.setTimeout(()=>api<Page>(endpoint(rule.id,kind)+'?'+queryString,undefined,'GET',undefined,task.signal).then(result=>{
      if(task.signal.aborted)return
      const max=Math.max(1,Math.ceil(result.matched/size))
      const actualPage=Math.min(result.page,max)
      position.page=actualPage
      if(page!==actualPage){setPage(actualPage);return}
      if(!result.rows.length)Object.assign(position,emptyPosition(),{query,page})
      setData(result)
    }).catch(e=>{if(!task.signal.aborted)setError(e.message)}),query?170:0)
    return ()=>{clearTimeout(timer);task.abort()}
  },[rule.id,rule.revision,kind,page,query,counter,position])
  function reload(){setCounter(n=>n+1);onChange()}
  function navigate(nextQuery:string,nextPage:number){
    if(query===nextQuery&&page===nextPage)return
    Object.assign(position,emptyPosition(),{query:nextQuery,page:nextPage})
    setData(null);setQuery(nextQuery);setPage(nextPage)
  }
  async function download(filtered:boolean){
    if(!data||downloading)return
    setDownloading(filtered?'filtered':'all');setExportIssue(null)
    const params=new URLSearchParams({revision:String(data.revision)})
    if(filtered)params.set('q',query.trim())
    try{
      const response=await fetch(BASE+endpoint(rule.id,kind)+'/export.xlsx?'+params,{credentials:'same-origin'})
      if(response.status===409){
        setExportIssue('changed');reload();return
      }
      if(!response.ok)throw new Error()
      const url=URL.createObjectURL(await response.blob())
      const link=document.createElement('a')
      link.href=url;link.download=listName(kind)+(filtered?tr('-搜索结果','-search-results'):'')+'.xlsx'
      document.body.append(link);link.click();link.remove()
      window.setTimeout(()=>URL.revokeObjectURL(url),1000)
    }catch{setExportIssue('error')}
    finally{setDownloading(null)}
  }
  const last=Math.max(1,Math.ceil((data?.matched||0)/size))
  return <>
    <div className="catalog-toolbar">
      <label className="search"><Search size={16}/><input aria-label={tr('搜索清单','Search this list')} placeholder={tr('搜索清单','Search this list')} maxLength={200} value={query} onChange={e=>navigate(e.target.value,1)}/></label>
      <button type="button" className="text-button" disabled={!data||!!downloading} aria-busy={downloading==='all'||undefined} onClick={()=>download(false)}><ReviewPendingLabel busy={downloading==='all'} waiting={tr('正在下载…','Downloading…')}><Download size={15}/>{tr('下载整表','Download entire list')}{data&&' ('+data.total+')'}</ReviewPendingLabel></button>
      {query.trim()&&<button type="button" className="text-button" disabled={!data||!!downloading} aria-busy={downloading==='filtered'||undefined} onClick={()=>download(true)}><ReviewPendingLabel busy={downloading==='filtered'} waiting={tr('正在导出…','Exporting…')}><Download size={15}/>{tr('导出搜索结果','Export search results')}{data&&' ('+data.matched+')'}</ReviewPendingLabel></button>}
      {writable&&<>
        <button className="text-button removal-link" disabled={!data?.total} onClick={()=>setClear(data)}>{tr('清空清单','Clear list')}</button>
        <button className="secondary compact" disabled={!data} onClick={()=>setDialog({action:'import'})}><Upload size={15}/>{tr('批量导入','Import list')}</button>
        <button className="secondary compact" disabled={!data} onClick={()=>setDialog({action:'edit'})}><Plus size={15}/>{tr('添加记录','Add row')}</button>
        <button className="primary compact" disabled={!data} onClick={()=>setDialog({action:'publish'})}>{tr('预览并发布','Preview and publish')}</button>
      </>}
    </div>
    {exportIssue&&<Notice tone={exportIssue==='error'?'error':'warn'} message={exportIssue==='error'?tr('导出失败，请重试','Export failed. Please try again.'):tr('清单已更新，请核对条数后重新导出','The list has changed. Check the row counts and export again.')}/>}
    {error?<><Notice tone="error" message={error}/><button className="text-button" onClick={reload}>{tr('重新加载','Reload')}</button></>:!data?<Busy/>:
    data.rows.length?<CatalogRows columns={data.columns} rows={data.rows} position={position} actions={writable?row=><>
      <button className="icon-button" title={systemText('编辑')} aria-label={systemText('编辑')} onClick={()=>setDialog({action:'edit',row})}><Pencil size={15}/></button>
      <button className="icon-button" title={tr('删除','Delete')} aria-label={tr('删除','Delete')} onClick={()=>setDialog({action:'delete',row})}><Trash2 size={15}/></button></>:undefined}/>
    :<Empty title={query.trim()?tr('没有匹配的记录','No matching rows'):tr('清单为空','This list is empty')}/>}
    {data&&<div className="catalog-pagination"><span>{tr(`共 ${data.matched} 条`,`${data.matched} rows`)}</span>
      <button className="icon-button" disabled={page<=1} aria-label={tr('上一页','Previous page')} onClick={()=>navigate(query,page-1)}><ChevronLeft size={17}/></button>
      <span>{page} / {last}</span><button className="icon-button" disabled={page>=last} aria-label={tr('下一页','Next page')} onClick={()=>navigate(query,page+1)}><ChevronRight size={17}/></button></div>}
    {dialog&&data&&<ChangeDialog dialog={dialog} rule={rule} kind={kind} data={data} onDirty={onDirty} close={()=>setDialog(null)}
      refresh={()=>{setDialog(null);reload();onStale()}} saved={()=>{setDialog(null);reload();notify(tr('草稿已保存','Draft saved'))}} published={next=>{setDialog(null);reload();published(next)}}/>}
    {clear&&<RemovalDialog title={tr('清空清单','Clear list')} confirmLabel={tr('确认清空','Clear all rows')}
      close={()=>setClear(null)} refresh={()=>{setClear(null);reload();onStale()}} remove={async key=>{
        await api(endpoint(rule.id,kind)+'/rows',{revision:clear.revision},'DELETE',key)
        setClear(null);navigate('',1);reload();notify(tr('草稿中的清单已清空','List cleared in the draft'))
      }}>
      <p>{tr(`将移除「${listName(kind)}」中的全部 ${clear.total} 条记录，发布草稿后生效。`,`This removes all ${clear.total} rows from ${listName(kind)}. The change takes effect when the draft is published.`)}</p>
      {query.trim()&&<p>{tr(`当前搜索匹配 ${clear.matched} 条。清空范围包括搜索结果以外的记录。`,`Your search matches ${clear.matched} rows. Clearing also removes rows outside the search results.`)}</p>}
    </RemovalDialog>}
  </>
}

function ChangeDialog({dialog,rule,kind,data,close,refresh,saved,published,onDirty}:{dialog:Dialog;rule:Rule;kind:Kind;data:Page;
  close:()=>void;refresh:()=>void;saved:()=>void;published:(r:Rule)=>void;onDirty:(value:boolean)=>void}){
  const [values,setValues]=useState<Values>(dialog.action==='edit'&&dialog.row?{...dialog.row.values}:{})
  const [file,setFile]=useState<File|null>(null),[preview,setPreview]=useState<Preview|null>(null)
  const [impact,setImpact]=useState<Impact|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[stale,setStale]=useState(false)
  const saving=useRef(false),[retry,setRetry]=useState(0)
  const list=endpoint(rule.id,kind), base=endpoint(rule.id)
  const original=dialog.action==='edit'?dialog.row?.values||{}:{}
  const dirty=dialog.action==='import'?!!file:dialog.action==='edit'&&data.columns.some(c=>String(values[c]??'')!==String(original[c]??''))
  useEffect(()=>{onDirty(dirty||busy);return ()=>onDirty(false)},[dirty,busy,onDirty])
  useEffect(()=>{
    if(dialog.action!=='publish')return
    const task=new AbortController()
    setError('');setImpact(null)
    api<Impact>(base+'/impact',{revision:data.revision},'POST',undefined,task.signal).then(setImpact).catch(e=>{
      if(!task.signal.aborted){setError(e.message);setStale(e.status===409)}
    })
    return ()=>task.abort()
  },[dialog.action,base,data.revision,retry])
  function quit(){
    if(!saving.current&&(!dirty||window.confirm(systemText('放弃未保存的修改？'))))close()
  }
  async function submit(event:React.FormEvent){
    event.preventDefault()
    if(saving.current||stale)return
    saving.current=true;setBusy(true);setError('')
    try{
      if(dialog.action==='publish'){
        if(!impact?.can_publish)return
        published(await api<Rule>(base+'/publish',{revision:impact.revision,preview_token:impact.preview_token}))
      }else if(dialog.action==='import'){
        if(!file)return
        const form=new FormData()
        form.append('file',file)
        if(!preview){
          setPreview(await api<Preview>(list+'/import/preview',form))
        }else{
          form.append('revision',String(preview.revision))
          form.append('sha256',preview.sha256)
          await api(list+'/import',form);saved()
        }
      }else if(dialog.action==='delete'){
        await api(list+'/rows/'+encodeURIComponent(dialog.row.id),{revision:data.revision},'DELETE');saved()
      }else{
        const fields=Object.fromEntries(Object.entries(values).map(([field,value])=>{
          if(typeof original[field]==='number'&&typeof value==='string'&&value.trim()&&Number.isFinite(Number(value))&&String(Number(value))===value.trim()) return [field,Number(value)]
          return [field,value]
        }))
        await api(list+'/rows'+(dialog.row?'/'+encodeURIComponent(dialog.row.id):''),{revision:data.revision,values:fields},dialog.row?'PATCH':'POST');saved()
      }
    }catch(e:any){setError(e.message);setStale(e.status===409)}
    finally{saving.current=false;setBusy(false)}
  }
  const title=dialog.action==='publish'?tr('发布分类清单','Publish classification lists'):dialog.action==='import'?tr('批量导入','Import list'):dialog.action==='edit'?(dialog.row?systemText('编辑'):tr('添加记录','Add row')):tr('删除记录','Delete row')
  const confirm=dialog.action==='publish'?tr('确认发布','Publish lists'):dialog.action==='delete'?tr('删除','Delete'):dialog.action==='edit'?tr('保存','Save'):preview?tr('应用到草稿','Apply to draft'):tr('预览导入','Preview import')
  const ready=dialog.action==='edit'?dirty:dialog.action==='import'?!!file:dialog.action==='publish'?impact?.can_publish:true
  return <Modal title={dialog.action==='publish'?title:listName(kind)+' · '+title} closeDisabled={busy} onClose={quit} wide={dialog.action!=='delete'}>
    <form className="modal-body" onSubmit={submit}>
      {dialog.action==='edit'&&<div className="catalog-edit-fields">{data.columns.map(c=><label key={c}>{label(c)}
        {typeof original[c]==='boolean'?<select disabled={busy} value={String(values[c]??'')} onChange={e=>{const value=e.target.value;setValues(prev=>({...prev,[c]:value===''?null:value==='true'}))}}>
          <option value="">—</option><option value="true">TRUE</option><option value="false">FALSE</option>
        </select>:<input disabled={busy} required={c===(kind==='accessories'?'备件名称 英文':'物料描述')} value={String(values[c]??'')} onChange={e=>{
          const text=e.target.value
          setValues(prev=>({...prev,[c]:text}))
        }}/>}</label>)}</div>}
      {dialog.action==='delete'&&<p>{tr('从草稿中删除这条记录？','Remove this row from the draft?')} <strong>{Object.values(dialog.row.values).filter(v=>v!=null&&v!=='').slice(0,2).join(' · ')}</strong></p>}
      {dialog.action==='import'&&<>
        <label>{tr('选择 Excel 工作簿','Choose an Excel workbook')}<input type="file" accept=".xlsx" disabled={busy} onChange={e=>{setFile(e.target.files?.[0]||null);setPreview(null);setError('')}}/></label>
        <p className="muted">{tr(`导入将替换草稿中的${listName(kind)}。其余两张清单保留。`,`This import replaces the ${listName(kind)} list in the draft and keeps the other two lists.`)}</p>
        {preview&&<>
          <CatalogChanges sheets={{[kind]:{before:preview.total-preview.added+preview.removed,after:preview.total,added:preview.added,updated:preview.updated,removed:preview.removed}}} source={{changes:preview.changes}} onStale={setStale}/>
        </>}
      </>}
      {dialog.action==='publish'&&(impact?<ImpactPreview impact={impact} draftId={rule.id} onStale={setStale}/>:!error&&<Busy/>)}
      {error&&<Notice tone="error" message={error}/>}
      {stale&&<button type="button" className="text-button" onClick={refresh}>{tr('重新读取清单','Reload lists')}</button>}
      {dialog.action==='publish'&&error&&!stale&&!impact&&<button type="button" className="text-button" onClick={()=>setRetry(n=>n+1)}>{tr('重新预览','Retry preview')}</button>}
      <div className="modal-actions"><button type="button" className="secondary" disabled={busy} onClick={quit}>{systemText('取消')}</button>
        <button type="submit" className="primary" disabled={busy||!ready||stale}>{confirm}</button></div>
    </form>
  </Modal>
}

function ImpactPreview({impact,draftId,onStale}:{impact:Impact;draftId:string;onStale:(stale:boolean)=>void}){
  return <>
    <div className="catalog-scope">{impact.warehouses.map(w=><WarehouseLabel key={w} code={w}/>)}</div>
    {impact.coverage&&<RuleCoverage rows={impact.coverage}/>}
    <CatalogChanges sheets={impact.sheets} source={{draftId,revision:impact.revision}} onStale={onStale}/>
    <p>{impact.rows?tr(`最近快照共 ${impact.rows} 行，${impact.changed} 行分类变化。`,`Latest snapshots: ${impact.rows} rows, ${impact.changed} classification changes.`):tr('暂无快照样本。','No snapshot samples available.')}</p>
    {!!impact.examples.length&&<div className="catalog-scroll"><table className="catalog-table"><thead><tr>{[systemText('物料号'),systemText('备件描述'),tr('原分类','Previous'),tr('新分类','New')].map(c=><th key={c}>{c}</th>)}</tr></thead>
      <tbody>{impact.examples.map((e,i)=><tr key={i}><td>{e.material_code}</td><td>{e.material_name}</td><td>{e.before.split('、').map(systemText).join(tr('、',', '))}</td><td>{e.after.split('、').map(systemText).join(tr('、',', '))}</td></tr>)}</tbody></table></div>}
    <p className="muted">{impact.can_publish?tr('发布后，新计划使用此次分类清单。','New plans will use these lists after publication.'):impact.missing_sheets?.length?tr('首次发布还需补齐','First publication also requires')+' · '+impact.missing_sheets.map(listName).join(tr('、',', ')):tr('当前草稿没有可发布的修改。','This draft has no changes to publish.')}</p>
  </>
}
