import {tr, systemText, getLanguage} from './i18n'
import './review-table-layout.css'
import {planMessage,tableDisplay} from './planMessages'
import {useImperativeHandle,useLayoutEffect,useRef,useState,type Ref} from 'react'
import {ArrowUp,ArrowDown,ArrowUpDown,Filter,SlidersHorizontal,ExternalLink} from 'lucide-react'
import {Badge} from './ui'
import ColumnFilterMenu,{describeFilter} from './ColumnFilterMenu'
import WindowedRows from './WindowedRows'
import {useDelayedLoading} from './BrandLoading'
import {fmt} from './api'
import type {ReactNode} from 'react'
import {RotateCcw} from 'lucide-react'
import {useReviewWidths,ResizeHandle,HeaderHeightHandle} from './ReviewColumns'
import {materialMarks,PlanQuantity} from './ReviewMaterial'

const IDENTITY_COLUMNS = ['material_code', 'material_name']
export const DEFAULT_COLUMNS = [
 ...IDENTITY_COLUMNS, 'local_abc', 'status', 'sea_plan_qty', 'air_plan_qty', 'future_qty', 'attention', 'decision',
]
const INVENTORY_COLUMNS = [
 ...IDENTITY_COLUMNS, 'on_hand_qty', 'in_transit_qty', 'on_order_qty', 'open_order_net_qty', 'net_supply_before_plan',
 'sea_plan_qty', 'air_plan_qty', 'future_qty', 'lower', 'upper', 'm', 'vehicle_parc', 'on_hand_months', 'future_days', 'delay_replenishment', 'turnover_warning',
]
const ALL_COLUMNS = [
 ...IDENTITY_COLUMNS, 'material_abc', 'open_order_net_qty', 'net_supply_before_plan', 'sea_plan_qty', 'air_plan_qty',
 'future_qty', 'lower', 'upper', 'status', 'attention', 'm', 'pipeline_days', 'future_days', 'is_key_model',
 'avg_sales_3m', 'avg_sales_6m', 'fleet_qty', 'future_fleet_qty', 'turnover_warning', 'vehicle_model', 'vehicle_parc', 'on_hand_months', 'delay_replenishment', 'advice', 'source_note', 'on_hand_qty', 'in_transit_qty', 'on_order_qty',
 'replacement_rate', 'replacement_target', 'sales_target', 'decision', 'reason', 'air_reason', 'override',
]

export function withMaterialColumns(columns:unknown):string[] {
 const saved=Array.isArray(columns)?columns.filter((key):key is string=>typeof key==='string'):DEFAULT_COLUMNS
 return [...new Set([...IDENTITY_COLUMNS,...saved])]
}

type Column = {key:string; label:string; type:string; sheet?:boolean; english?:string}
type ViewPreset = 'quick'|'inventory'|'all'|'custom'
type ViewPreference = {preset:ViewPreset;columns:string[]}
type Density = 'compact' | 'standard'
function sameColumns(a:string[],b:string[]){return a.length===b.length&&a.every((key,index)=>key===b[index])}
function columnTitle(c:Column){return getLanguage()==='en'&&c.english?c.english:systemText(c.label)}

function revealFocusedHeader(control:HTMLElement) {
 const cell=control.closest('th'),table=cell?.closest('table'),scroll=table?.parentElement
 if(!cell || !table || !scroll || table.dataset.resizing || !control.matches(':focus-visible') || scroll.scrollWidth<=scroll.clientWidth)return
 const header=cell.parentElement
 if(!header)return
 const lastPinned=header.querySelector<HTMLTableCellElement>(table.dataset.pinName==='true'?'.material-col':table.dataset.pinCode==='true'?'.material-code-col':'.check-cell')
 const pinnedActions=table.dataset.pinActions==='true'&&table.dataset.reviewActions==='true'?header.querySelector('.review-actions'):null
 if((lastPinned&&cell.cellIndex<=lastPinned.cellIndex)||cell===pinnedActions)return
 const port=scroll.getBoundingClientRect(),scale=port.width/scroll.offsetWidth
 const left=lastPinned?.getBoundingClientRect().right??port.left
 const right=pinnedActions?.getBoundingClientRect().left??(port.left+scroll.clientWidth*scale)
 if(right<=left)return
 const whole=cell.getBoundingClientRect()
 const target=whole.width<=right-left?whole:control.getBoundingClientRect()
 const delta=target.left<left?target.left-left:target.right>right?target.right-right:0
 if(Math.abs(delta)>0.5)scroll.scrollLeft+=delta/scale
}

export function readView(owner:string):ViewPreference {
 try{
  const current=JSON.parse(localStorage.getItem('plan-columns-v3-'+owner)||'null')
  if(current?.preset==='sheet')return {preset:'all',columns:[]}
  if(current&&['quick','inventory','all','custom'].includes(current.preset)&&Array.isArray(current.columns))return current
  const old=withMaterialColumns(JSON.parse(localStorage.getItem('plan-columns-v2-'+owner)||'null'))
  for(const [preset,keys] of [['quick',DEFAULT_COLUMNS],['inventory',INVENTORY_COLUMNS],['all',ALL_COLUMNS]] as const){
   if([[],['local_abc'],['open_order_net_qty'],['net_supply_before_plan']].some(omit=>{
    const candidate=keys.filter(k=>!omit.includes(k))
    return preset==='all'?candidate.length===old.length&&candidate.every(k=>old.includes(k)):sameColumns(old,candidate)
   }))return {preset,columns:[]}
  }
  return {preset:'custom',columns:old}
 }catch{return {preset:'quick',columns:[]}}
}
export function viewColumns(pref:ViewPreference,catalog:Column[],currentBasis:string){
 const keys=catalog.map(c=>c.key)
 const saved=pref.preset==='all'?catalog.filter(c=>c.sheet).map(c=>c.key):pref.preset==='quick'?DEFAULT_COLUMNS:
  pref.preset==='inventory'?INVENTORY_COLUMNS:pref.columns.map(k=>['net_supply_before_plan','open_order_net_qty'].includes(k)?currentBasis:k)
 return withMaterialColumns(saved.filter(k=>keys.includes(k)))
}
type ViewControlsProps = {
 preset: ViewPreset
 onChange: (preset:ViewPreset) => void
 density: Density
 onDensityChange: (density: Density) => void
 disabled?: boolean
}

export function TableViewControls({preset, onChange, density, onDensityChange, disabled}: ViewControlsProps) {
 const presets = [
  {key:'quick', label:systemText("快速审核")},{key:'inventory', label:systemText("库存依据")},
  {key:'all', label:systemText("完整数据")},
 ]
 return <div className="table-view-controls">
  <select aria-label={systemText("表格视图")} value={preset} disabled={disabled} onChange={e=>onChange(e.target.value as ViewPreset)}>
   {presets.map(p=><option key={p.key} value={p.key}>{p.label}</option>)}
   {preset==='custom' && <option value="custom">{systemText("自定义视图")}</option>}
  </select>
  <select aria-label={systemText("表格密度")} value={density} disabled={disabled} onChange={e=>onDensityChange(e.target.value as Density)}>
   <option value="compact">{systemText("紧凑行距")}</option><option value="standard">{systemText("标准行距")}</option>
  </select>
 </div>
}

export type TableState={filters:Record<string,any>;sortKey:string;sortDirection:string}
export const EMPTY_TABLE:TableState={filters:{},sortKey:'',sortDirection:'asc'}
export function ColumnPicker({columns,visible,onChange,onReset,onResetDimensions,disabled}:{columns:Column[];visible:string[];onChange:(v:string[])=>void;onReset:()=>void;onResetDimensions:()=>void;disabled?:boolean}){
 return <details className="column-settings">
  <summary><SlidersHorizontal size={14}/>{systemText("显示列")}</summary>
  <div className="dropdown column-picker">
   <button type="button" className="text-button header-defaults" disabled={disabled} onClick={e=>{
    onResetDimensions()
    const menu=e.currentTarget.closest('details')
    if(menu){menu.open=false;menu.querySelector('summary')?.focus({preventScroll:true})}
   }}><RotateCcw size={14}/>{tr('恢复默认表头尺寸','Reset header dimensions')}</button>
   {columns.filter(c=>!IDENTITY_COLUMNS.includes(c.key)).map(c=><label className="check-row" key={c.key}>
    <input type="checkbox" disabled={disabled} checked={visible.includes(c.key)} onChange={e=>onChange(e.target.checked?[...visible,c.key]:visible.filter(k=>k!==c.key))}/>{columnTitle(c)}
   </label>)}
   <button className="text-button" disabled={disabled} onClick={onReset}>{systemText("恢复快速审核视图")}</button>
  </div>
 </details>
}

export default function ReviewTable({ver,loadState,loadRows,rangeKey,visible,resetDimensionsRef,layoutOwner,layoutPreset,filterContext,onReorder,quickActions,state,onState,editable,reviewing,dirty,busy=false,selected,setSelected,edits,setNumber,onDetail}:{ver:any;rangeKey:string;loadRows:(ids:string[],signal:AbortSignal)=>Promise<void>;loadState:'ready'|'pending'|'failed';visible:string[];resetDimensionsRef:Ref<()=>void>;layoutOwner:string;layoutPreset:ViewPreset;filterContext:string;onReorder:(keys:string[])=>void;quickActions?:(row:any)=>ReactNode;state:TableState;onState:(s:TableState)=>void;editable:boolean;reviewing:boolean;dirty:boolean;busy?:boolean;selected:Set<string>;setSelected:(fn:(s:Set<string>)=>Set<string>)=>void;edits:any;setNumber:(id:string,key:string,value:string)=>void;onDetail:(r:any,trigger:HTMLButtonElement)=>void}){
 const [filterCol,setFilterCol]=useState<(Column & {anchor:HTMLButtonElement})|null>(null)
 const dragging=useRef('')
 const pointedHeader=useRef<HTMLTableCellElement|null>(null)
 function pointToHeader(header:HTMLTableCellElement|null){
  if(pointedHeader.current===header)return
  pointedHeader.current?.removeAttribute('data-body-hover')
  header?.setAttribute('data-body-hover','')
  pointedHeader.current=header
 }
 const [source,setSource]=useState('')
 const [drop,setDrop]=useState<{key:string;edge:'before'|'after'}|null>(null)
 const [announcement,setAnnouncement]=useState('')
 const staleRows=loadState!=='ready'
 const scroll=useRef<HTMLDivElement>(null)
 useLayoutEffect(()=>{if(scroll.current)scroll.current.scrollTop=0},[rangeKey])
 const showProgress=useDelayedLoading(loadState==='pending')
 const catalog:Column[] = (ver.columns || []).map((c:Column)=>({...c,label:columnTitle(c)}))
 const orderedKeys = withMaterialColumns(visible)
 const columns = orderedKeys.map(key=>catalog.find(c=>c.key===key)).filter((c):c is Column=>!!c)
 const view = columns.map(c=>c.key).join(',')
 const checkWidth = editable || reviewing ? 38 : 0
 const actionWidth = reviewing && quickActions ? 108 : 48
 const layout = useReviewWidths(layoutOwner,layoutPreset,view,columns,checkWidth,actionWidth,editable)
 useImperativeHandle(resetDimensionsRef,()=>layout.resetDimensions)
 const locked = dirty || busy
 function nextOrder(from:string,to:string,edge:'before'|'after'){
  if(locked||from===to||!orderedKeys.includes(from)||!orderedKeys.includes(to)||IDENTITY_COLUMNS.includes(from)||IDENTITY_COLUMNS.includes(to))return null
  const next=orderedKeys.filter(k=>k!==from)
  next.splice(next.indexOf(to)+(edge==='after'?1:0),0,from)
  return sameColumns(next,orderedKeys)?null:next
 }
 function finishDrag(){dragging.current='';setSource('');setDrop(null)}
 function reorder(from:string,to:string,edge:'before'|'after'){
  const next=nextOrder(from,to,edge)
  if(next){
   onReorder(next)
   const label=catalog.find(c=>c.key===from)?.label||from,position=next.indexOf(from)+1
   setAnnouncement(tr(`${label}已移至第 ${position} 列`,`${label} moved to column ${position}`))
  }
 }
 function edgeAt(th:HTMLTableCellElement,x:number):'before'|'after' {
  const rect=th.getBoundingClientRect()
  return x<rect.left+rect.width/2?'before':'after'
 }
 const pageIds:string[]=ver.page_ids??ver.items.map((row:any)=>row.id)
 const pageSelected = pageIds.length > 0 && pageIds.every(id=>selected.has(id))
 const pageMixed = !pageSelected && pageIds.some(id=>selected.has(id))
 function selectPage(checked:boolean){
  setSelected(current=>{
   const next=new Set(current)
   for(const id of pageIds){if(checked)next.add(id);else next.delete(id)}
   return next
  })
 }
 function sort(key:string){onState({...state,sortKey:state.sortKey===key&&state.sortDirection==='desc'?'':key,sortDirection:state.sortKey===key&&state.sortDirection==='asc'?'desc':'asc'})}
 function toggleColumnMenu(column:Column,anchor:HTMLButtonElement){
  setFilterCol(current=>current?.key===column.key?null:{...column,anchor})
 }
 function cell(row:any,col:any,marks:ReturnType<typeof materialMarks>){const i=row.input,v=row.table_values?.[col.key],d=row.decision
  if(col.key==='material_code')return <span className="material-code-value" title={i.material_code}>{i.material_code}</span>
  if(col.key==='material_name')return <><button className="material-link" title={i.material_name||''} disabled={locked} onClick={e=>onDetail(row,e.currentTarget)}>{i.material_name||'—'}</button><small className="material-meta"><span>{i.material_abc||systemText("未分类")}</span>{marks.special.map(mark=><em key={mark.key} className="material-mark special" title={mark.basis} aria-label={mark.label+' · '+mark.basis}>{mark.label}</em>)}{marks.size&&<em className={'material-mark '+(marks.highlighted?'large':'neutral')} title={tableDisplay('size',marks.size)}>{tableDisplay('size',marks.size)}</em>}{editable&&row.return_requested&&<em className="exception-tag">{systemText("上版需修改")}</em>}{row.submission_override&&row.submission_override.mode!=='advisory'&&<em className="exception-tag">{systemText("带问题提交")}</em>}{d?.forced&&<em className="exception-tag">{systemText("例外终审")}</em>}</small></>
  if(editable&&['sea_plan_qty','air_plan_qty'].includes(col.key))return <PlanQuantity value={edits[row.id]?.[col.key]??i[col.key]??''}
   step={i.quantity_step||1} label={i.material_code+' '+col.label} disabled={busy}
   edited={edits[row.id]?.[col.key]!==undefined} onChange={value=>setNumber(row.id,col.key,value)}/>
  if(['on_hand_months','pipeline_days','future_days'].includes(col.key)&&row.result.m==='0'&&'advice' in row.result)return <span className="muted">{systemText("无销量")}</span>
  if(col.key==='status'){const r=row.result;return <><Badge value={['ERROR','PENDING'].includes(r.data_status)?r.data_status:r.review_mode==='AUTO'?r.quantity_status:r.review_mode}/>{r.turnover_warning&&<small className="text-coral">{planMessage(r.turnover_warning)}</small>}{r.delay_replenishment&&<small className="text-coral">{systemText("建议延迟补货")}</small>}</>}
  if(col.key==='decision'){
   const reason=d?d.reason:row.return_requested?row.return_reason:''
   return <>{d?<Badge value={d.status} label={systemText(v)}/>:v==="需修改"?<Badge value="RETURNED" label={systemText(v)}/>:<span className="muted">{systemText(v)}</span>}
    {reason&&<small className="decision-reason" title={reason}>{reason}</small>}</>
  }
  if(col.type==='number'||col.key==='replacement_rate'){
   const value=col.key==='replacement_rate'&&v!=null?fmt(Number(v)*100)+'%':fmt(v)
   return <span className="mono review-number" title={value}>{value}</span>
  }
  const display=tableDisplay(col.key,v)
  return <span className={['reason','air_reason','attention'].includes(col.key)?'clipped-cell':''} title={display}>{display||'—'}</span>
 }
 function columnClass(c:Column){return c.key==='material_code'?'material-code-col':c.key==='material_name'?'material-col':c.key==='sea_plan_qty'?'numeric-col sea-col':c.key==='air_plan_qty'?'numeric-col air-col':c.type==='number'?'numeric-col':undefined}
 const count=Object.keys(state.filters).length
 return <>
  {(count>0||state.sortKey)&&<div className="table-query-state">
   <span>{count>0?tr(`${count} 列筛选 · `,`${count} active column filters · `):''}{ver.total} / {ver.summary.total} {systemText("行")}{state.sortKey?' · '+(catalog.find(c=>c.key===state.sortKey)?.label||'')+' '+(state.sortDirection==='asc'?systemText("升序"):systemText("降序")):''}</span>
   {Object.entries(state.filters).map(([key,rule])=>{
    const label=(catalog.find(c=>c.key===key)?.label||key)+' · '+describeFilter(key,rule)
    return <button key={key} type="button" className="filter-chip" disabled={locked} title={label+' · '+systemText('清除此列筛选')} onClick={()=>{const filters={...state.filters};delete filters[key];onState({...state,filters})}}>{label} ×</button>
   })}
   <button disabled={locked} className="text-button" onClick={()=>onState(EMPTY_TABLE)}>{systemText("清除筛选与排序")}</button>
  </div>}
  {showProgress&&<div className="plan-query-strip" role="status">
   <span className="brand-wait-track" aria-hidden="true"/><span className="review-sr-only">{tr('正在更新明细…','Updating line items…')}</span>
  </div>}
  <div ref={scroll} className="table-scroll plan-scroll" aria-busy={loadState==='pending'}>
   <span className="review-sr-only" role="status">{announcement}</span>
   <table className="plan-table expanded-table layout-table" ref={layout.tableRef} style={layout.style} data-reordering={!!source} data-review-actions={Boolean(reviewing&&quickActions)} aria-label={systemText("计划物料")}
    onPointerOver={e=>{
     const cell=e.pointerType!=='touch'&&e.target instanceof Element?e.target.closest('td'):null
     const header=cell&&cell.colSpan===1&&cell.closest('table')===e.currentTarget?e.currentTarget.tHead?.rows[0]?.cells[cell.cellIndex]:null
     pointToHeader(header?.hasAttribute('data-col')?header:null)
    }} onPointerLeave={()=>pointToHeader(null)} onPointerCancel={()=>pointToHeader(null)}>
    <colgroup>
     {checkWidth>0&&<col style={{width:checkWidth}}/>}
     {columns.map(c=><col key={c.key} style={{width:'var(--width-'+c.key+')'}}/>)}
     <col/>
    </colgroup>
    <thead onFocusCapture={e=>{pointToHeader(null);revealFocusedHeader(e.target)}}><tr>
     {(editable||reviewing)&&<th className="check-cell"><input type="checkbox" aria-label={systemText("选择当前页")} disabled={busy||staleRows||!ver.items.length} checked={pageSelected} ref={el=>{if(el)el.indeterminate=pageMixed}} onChange={e=>selectPage(e.target.checked)}/></th>}
     {columns.map((c,index)=>{
      const movable=!locked&&!IDENTITY_COLUMNS.includes(c.key)
      const dragHint=movable?tr('拖动换序','Drag to reorder'):''
      return <th key={c.key} scope="col" data-col={c.key} data-movable={movable||undefined} className={columnClass(c)} aria-sort={state.sortKey===c.key?state.sortDirection==='asc'?'ascending':'descending':'none'}
      data-drag-source={source===c.key||undefined} data-drop-edge={drop?.key===c.key?drop.edge:undefined}
      onDragStart={e=>{
       if(!movable||!(e.target instanceof Element)||!e.target.closest('[draggable="true"]')){e.preventDefault();return}
       pointToHeader(null);dragging.current=c.key;setSource(c.key);setFilterCol(null)
       e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',c.key)
       const rect=e.currentTarget.getBoundingClientRect()
       e.dataTransfer.setDragImage(e.currentTarget,e.clientX-rect.left,e.clientY-rect.top)
      }} onDragEnd={finishDrag}
      onDragOver={e=>{
       if(!dragging.current)return
       const edge=edgeAt(e.currentTarget,e.clientX)
       if(!nextOrder(dragging.current,c.key,edge)){setDrop(null);return}
       e.preventDefault();e.dataTransfer.dropEffect='move'
       setDrop(previous=>previous?.key===c.key&&previous.edge===edge?previous:{key:c.key,edge})
      }}
      onDragLeave={e=>{if(!(e.relatedTarget instanceof Node)||!e.currentTarget.contains(e.relatedTarget))setDrop(prev=>prev?.key===c.key?null:prev)}}
      onDrop={e=>{if(dragging.current){e.preventDefault();reorder(dragging.current,c.key,edgeAt(e.currentTarget,e.clientX));finishDrag()}}}>
      <span className="column-hover-surface" aria-hidden="true" draggable={movable} title={movable?dragHint:undefined}/>
      <div className="table-column-head"
       onKeyDown={e=>{if(e.altKey&&['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();const left=e.key==='ArrowLeft';reorder(c.key,orderedKeys[index+(left?-1:1)],left?'before':'after')}}}>
       <div className="column-full-head">
       <button className="column-sort" disabled={locked} draggable={movable} aria-keyshortcuts={movable?'Alt+ArrowLeft Alt+ArrowRight':undefined}
        onClick={()=>sort(c.key)} title={(c.key==='override'?c.label+' · '+tr('记录本行提交时的提醒和历史例外终审。审批结果见「审批是否同意」。','Submission warnings and historical final overrides. See the approval decision for the outcome.'):c.key==='adjusted_decision'&&ver.rule?.model==='V4'?tr('按调整后海运量重算的系统建议。实际决定见「首次审批是否同意」。','System advice for the trial sea quantity. See Initial review decision for the signed outcome.'):c.label+systemText(" · 切换排序"))+(movable?' · '+dragHint:'')} aria-label={systemText("排序 ")+c.label}><span>{c.label}</span>
       </button>
       <div className="column-tools">
       <button className={'sort-control'+(state.sortKey===c.key?' is-sorted':'')} type="button" disabled={locked} onClick={()=>sort(c.key)}
        aria-label={tr('切换排序 · ','Change sort · ')+c.label} title={c.label+' · '+(state.sortKey!==c.key?systemText('升序'):state.sortDirection==='asc'?systemText('降序'):tr('清除排序','Clear sort'))}>
        {state.sortKey!==c.key?<ArrowUpDown size={14}/>:state.sortDirection==='asc'?<ArrowUp size={13}/>:<ArrowDown size={13}/>}</button>
       <button className={state.filters[c.key]?'filter-active':''} disabled={locked} data-usage-target="filter" aria-haspopup="dialog" aria-expanded={filterCol?.key===c.key} onClick={e=>toggleColumnMenu(c,e.currentTarget)} aria-label={systemText("筛选 ")+c.label} title={systemText("筛选 ")+c.label}><Filter size={12}/></button></div>
       </div>
       <button type="button" className="column-compact-menu" disabled={locked} draggable={movable} aria-keyshortcuts={movable?'Alt+ArrowLeft Alt+ArrowRight':undefined}
        data-active={Boolean(state.filters[c.key])||state.sortKey===c.key||undefined} data-usage-target="filter"
        aria-haspopup="dialog" aria-expanded={filterCol?.key===c.key} onClick={e=>toggleColumnMenu(c,e.currentTarget)}
        aria-label={tr('排序与筛选 · ','Sort and filter · ')+c.label} title={c.label+' · '+tr('排序与筛选','Sort and filter')+(movable?' · '+dragHint:'')}>
        <span>{c.label}</span>
       </button>
      </div>
      <ResizeHandle column={c} editable={editable} width={layout.widths[c.key]} preview={layout.preview} resize={layout.resize}/>
      <HeaderHeightHandle height={layout.height} keyboard={index===0} preview={layout.previewHeight} save={layout.saveHeight}/>
     </th>})}
     <th scope="col" aria-label={systemText("操作")} className="review-actions"><div className="layout-action-head">{(actionWidth>48||!layout.customized)&&systemText("操作")}{layout.customized&&<button type="button" title={systemText("恢复当前视图默认列宽")} aria-label={systemText("恢复当前视图默认列宽")} onClick={layout.reset}><RotateCcw size={13}/></button>}</div></th>
    </tr></thead>
    <WindowedRows inert={staleRows} rows={ver.items} pageIds={ver.page_ids} loadRows={loadRows} columns={columns.length+(editable||reviewing?2:1)}>{(r:any)=>{
     const marks=materialMarks(r)
     return <tr key={r.id} data-material-row={r.id} className={[selected.has(r.id)&&'selected',marks.special.length>0&&'special-row',marks.highlighted&&'large-row'].filter(Boolean).join(' ')}>
     {(editable||reviewing)&&<td className="check-cell"><input type="checkbox" aria-label={systemText("选择 ")+r.input.material_code} disabled={busy} checked={selected.has(r.id)} onChange={e=>{
      const checked=e.target.checked
      setSelected(current=>{const next=new Set(current);if(checked)next.add(r.id);else next.delete(r.id);return next})
     }}/></td>}
     {columns.map(c=><td key={c.key} className={columnClass(c)}>{cell(r,c,marks)}</td>)}
     <td className="review-actions"><div>{reviewing&&quickActions?.(r)}<button className="row-detail-link" disabled={locked} onClick={e=>onDetail(r,e.currentTarget)} title={systemText("查看 ")+r.input.material_code} aria-label={systemText("查看 ")+r.input.material_code}><ExternalLink size={15}/></button></div></td>
    </tr>}}</WindowedRows>
   </table>
  </div>
 {!ver.items.length&&<div className="filtered-empty">{ver.summary.total?systemText("没有符合当前筛选条件的物料。"):systemText("暂无计划物料")}</div>}
 {filterCol&&<ColumnFilterMenu key={filterCol.key} anchor={filterCol.anchor} column={catalog.find(c=>c.key===filterCol.key)||filterCol} rule={state.filters[filterCol.key]||{}} filters={state.filters} revision={ver.revision} optionsPath={'/versions/'+ver.id+'/column-options/'+filterCol.key+filterContext} sortDirection={state.sortKey===filterCol.key?state.sortDirection:undefined} onSort={dir=>{onState({...state,sortKey:dir?filterCol.key:'',sortDirection:dir||'asc'});setFilterCol(null)}} onClose={()=>setFilterCol(null)} onApply={rule=>{const filters={...state.filters};if(rule)filters[filterCol.key]=rule;else delete filters[filterCol.key];onState({...state,filters});setFilterCol(null)}}/>}</>
}
