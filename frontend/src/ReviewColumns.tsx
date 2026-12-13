import {tr, systemText} from './i18n'
import {useLayoutEffect, useRef, useState, type CSSProperties, type PointerEvent} from 'react'

type Column = {key:string; label:string; type:string}
type Widths = Record<string,number>
const defaults: Widths = {
  material_code:136, material_name:144, material_type:76, vehicle_model:80,
  local_abc:82, material_abc:92, is_key_model:94, large_value_flag:102,
  maintenance:56, small:56, quantity_status:92, delay_replenishment:94,
  status:100, decision:98, adjusted_plan:90, lower:64, upper:64,
  attention:112, reason:120, air_reason:120, advice:128, source_note:120, review_note:120,
}
const defaultHeight=48
const minHeight=28
const maxHeight=240
const maximum=1200
function hasQuantityEditor(key:string, editable:boolean) {
  return editable && (key==='sea_plan_qty' || key==='air_plan_qty')
}
function minimum(key:string, editable:boolean) {
  if(hasQuantityEditor(key,editable))return 72
  if(key==='material_code' || key==='material_name')return 48
  return 40
}
function widthFor(column:Column, saved:Widths, editable:boolean) {
  const value = saved[column.key]
  // Clamp the displayed width only. A narrower read-only preference survives editing.
  if(Number.isFinite(value))return Math.max(minimum(column.key,editable), Math.min(maximum,Math.round(value)))
  if(hasQuantityEditor(column.key,editable))return 88
  return defaults[column.key] ?? (column.type==='number' ? 76 : column.type==='enum' ? 72 : 96)
}
function readWidths(storageKey:string):Widths|null {
  try {
    const value = JSON.parse(localStorage.getItem(storageKey)||'null')
    if(!value || typeof value!=='object' || Array.isArray(value))return null
    return Object.fromEntries(Object.entries(value).filter((pair):pair is [string,number]=>Number.isFinite(pair[1])))
  } catch {return null}
}
function updatePinning(table:HTMLTableElement, check:number, code:number, name:number, resizedKey?:string) {
  const scroll=table.parentElement
  if(!scroll || table.dataset.resizing)return
  const available=scroll.clientWidth
  const pinnedFlag=resizedKey==='material_code'?'pinCode':resizedKey==='material_name'?'pinName':null
  const anchor=pinnedFlag && table.dataset[pinnedFlag]==='true' ? table.tHead?.querySelector<HTMLElement>(`th[data-col="${resizedKey}"]`) : null
  const edge=anchor?.getBoundingClientRect().right
  // A growing frozen column may need to unpin. Keep its divider in view.
  // Re-pin a previously scrolling column only once it reaches its home position.
  const canPin=(flag:'pinCode'|'pinName')=>scroll.scrollLeft<=0 || table.dataset[flag]!=='false'
  table.dataset.pinCode = String(check+code <= available*0.55 && canPin('pinCode'))
  table.dataset.pinName = String(table.dataset.pinCode==='true' && check+code+name <= available*0.55 && canPin('pinName'))
  table.dataset.pinActions = String(available >= 760)
  if(anchor && edge!==undefined && pinnedFlag && table.dataset[pinnedFlag]==='false'){
    const bounds=anchor.getBoundingClientRect()
    scroll.scrollLeft+=(bounds.right-edge)/(bounds.width/anchor.offsetWidth || 1)
  }
}

export function useReviewWidths(owner:string, preset:string, view:string, columns:Column[], check:number, actions:number, editable:boolean) {
  const prefix='plan-review-widths-v1:'+owner+':'
  const storageKey='plan-review-widths-v2:'+owner+':'+preset
  type Profile={owner:string;key:string;view:string;widths:Widths}
  function load(previous?:Profile):Profile{
    let widths=readWidths(storageKey)
    if(widths===null){
      const keys=[view.split(',').sort().join(','),view]
      if(view==='material_code,material_name,local_abc,status,sea_plan_qty,air_plan_qty,future_qty,attention,decision'){
        const legacy=view.replace(',local_abc','')
        keys.push(legacy.split(',').sort().join(','),legacy)
      }
      const legacy=keys.map(key=>readWidths(prefix+key)).find(value=>value!==null)
      widths=legacy??{}
    }
    if(preset==='custom' && previous?.owner===owner){
      // Showing, hiding or reordering a column starts from the current layout.
      for(const key of previous.view.split(',')){
        if(key in previous.widths)widths[key]=previous.widths[key]
        else delete widths[key]
      }
    }
    return {owner,key:storageKey,view,widths}
  }
  const [profile,setProfile] = useState(()=>load())
  const current=profile.key!==storageKey?load(profile):profile.view!==view?{...profile,view}:profile
  if(current!==profile)setProfile(current)
  const saved=current.widths
  useLayoutEffect(()=>{
    try {localStorage.setItem(current.key,JSON.stringify(current.widths))} catch { /* Browser storage is optional. */ }
  },[current])
  const heightKey='plan-review-header-height:'+owner
  function storedHeight(){
    try {
      const value=Number(localStorage.getItem(heightKey))
      return value>=minHeight&&value<=maxHeight?Math.round(value):defaultHeight
    } catch {return defaultHeight}
  }
  const [heightProfile,setHeightProfile]=useState(()=>({key:heightKey,value:storedHeight()}))
  const height=heightProfile.key===heightKey?heightProfile.value:storedHeight()
  const tableRef = useRef<HTMLTableElement>(null)
  const widths:Widths = Object.fromEntries(columns.map(c=>[c.key,widthFor(c,saved,editable)]))
  const [available,setAvailable]=useState(0)
  let total = check + actions + Object.values(widths).reduce((a,b)=>a+b,0)
  // Distribute unused desktop space across unsized columns, keeping pinned offsets in pixels.
  if(preset==='quick' && available>total){
    const flexible=Object.keys(widths).filter(key=>!(key in saved))
    const base=flexible.reduce((sum,key)=>sum+widths[key],0)
    const extra=available-total
    for(const key of flexible){
      const add=Math.floor(extra*widths[key]/base)
      widths[key]+=add
      total+=add
    }
  }
  const pinCode = widths.material_code || 0, pinName = widths.material_name || 0
  useLayoutEffect(()=>{
    const table=tableRef.current, parent=table?.parentElement
    if(!table || !parent) return
    const sync=()=>{
      setAvailable(parent.clientWidth)
      updatePinning(table,check,pinCode,pinName)
    }
    sync()
    const observer=new ResizeObserver(sync)
    observer.observe(parent)
    const onScroll=()=>{if(parent.scrollLeft===0)sync()}
    parent.addEventListener('scroll',onScroll,{passive:true})
    return ()=>{observer.disconnect();parent.removeEventListener('scroll',onScroll)}
  },[check,pinCode,pinName])
  const style = {width:total,'--check-width':check+'px','--review-header-height':height+'px', ...Object.fromEntries(
    Object.entries(widths).map(([key,value])=>['--width-'+key,value+'px'])
  )} as CSSProperties
  function preview(key:string,width:number) {
    const table=tableRef.current
    if(!table) return
    table.style.setProperty('--width-'+key,width+'px')
    table.style.width=(total-widths[key]+width)+'px'
  }
  function save(widths:Widths) {
    setProfile({owner,key:storageKey,view,widths})
  }
  function resize(key:string,width:number) {
    const column=columns.find(c=>c.key===key)
    if(!column) return
    const next={...saved,[key]:width}
    if(width===widthFor(column,{},editable)) delete next[key]
    preview(key,width)
    if(tableRef.current)updatePinning(tableRef.current,check,key==='material_code'?width:pinCode,key==='material_name'?width:pinName,key)
    save(next)
  }
  function previewHeight(value:number){tableRef.current?.style.setProperty('--review-header-height',value+'px')}
  function saveHeight(value:number){
    setHeightProfile({key:heightKey,value});previewHeight(value)
    try{localStorage.setItem(heightKey,String(value))}catch{/* Browser storage is optional. */}
  }
  function resetDimensions(){
    save({})
    saveHeight(defaultHeight)
  }
  return {tableRef,style,widths,preview,resize,height,previewHeight,saveHeight,resetDimensions,reset:()=>save({}),customized:Object.keys(saved).length>0}
}

type ResizeProps = {column:Column; width:number; editable:boolean; preview:(key:string,width:number)=>void; resize:(key:string,width:number)=>void}
export function ResizeHandle({column,width,editable,preview,resize}:ResizeProps) {
  const key=column.key
  return <DimensionGrip value={width} min={minimum(key,editable)} max={maximum} base={widthFor(column,{},editable)} label={tr(`调整${column.label}列宽`,`Resize ${column.label} column`)}
    title={systemText("拖动调整列宽，双击恢复默认")} preview={v=>preview(key,v)} save={v=>resize(key,v)}/>
}
export function HeaderHeightHandle({height,keyboard,preview,save}:{height:number;keyboard:boolean;preview:(v:number)=>void;save:(v:number)=>void}){
  return <DimensionGrip horizontal keyboard={keyboard} value={height} min={minHeight} max={maxHeight} base={defaultHeight}
    label={tr('调整表头高度','Resize header height')} title={tr('拖动调整表头高度，双击恢复默认','Drag to resize header height. Double-click to reset.')} preview={preview} save={save}/>
}
type GripProps={value:number;min:number;max:number;base:number;label:string;title:string;horizontal?:boolean;keyboard?:boolean;preview:(v:number)=>void;save:(v:number)=>void}
type GripDrag={
  pointer:number; origin:number; start:number; scale:number; initial:number; next:number; moved:boolean
  handle:HTMLSpanElement; table:HTMLTableElement; minWidth:string
}
function releaseGrip(d:GripDrag){
  delete d.table.dataset.resizing
  delete d.handle.dataset.resizing
  d.table.style.minWidth=d.minWidth
  if(d.handle.hasPointerCapture(d.pointer))d.handle.releasePointerCapture(d.pointer)
}
function DimensionGrip({value,min,max,base,label,title,horizontal=false,keyboard=true,preview,save}:GripProps){
  const drag=useRef<GripDrag|null>(null)
  useLayoutEffect(()=>()=>{if(drag.current){releaseGrip(drag.current);drag.current=null}},[])
  const [decrease,increase]=horizontal?['ArrowUp','ArrowDown']:['ArrowLeft','ArrowRight']
  function clamp(size:number){return Math.max(min,Math.min(max,Math.round(size)))}
  function move(e:PointerEvent<HTMLSpanElement>){
    const d=drag.current
    if(!d||d.pointer!==e.pointerId)return
    const delta=((horizontal?e.clientY:e.clientX)-d.origin)/d.scale
    if(!d.moved && delta===0)return
    d.moved=true
    d.next=delta===0?d.initial:clamp(d.start+delta)
    preview(d.next)
    d.handle.setAttribute('aria-valuenow',String(d.next))
  }
  function finish(cancel:boolean){
    const d=drag.current
    if(!d)return
    drag.current=null
    releaseGrip(d)
    if(cancel){
      preview(d.initial)
      d.handle.setAttribute('aria-valuenow',String(d.initial))
    }else if(d.moved && d.next!==d.initial)save(d.next)
  }
  return <span className={horizontal?'review-height-grip':'review-column-grip'} role="separator" aria-orientation={horizontal?'horizontal':'vertical'} tabIndex={keyboard?0:-1}
    aria-label={label} aria-valuemin={min} aria-valuemax={max} aria-valuenow={value}
    title={title} onClick={e=>e.stopPropagation()} onDoubleClick={e=>{e.preventDefault();e.stopPropagation();save(base)}}
    onKeyDown={e=>{
      // Keep shortcuts such as / and Tab from moving focus during pointer capture.
      if(drag.current){
        e.preventDefault()
        e.stopPropagation()
        if(e.key==='Escape')finish(true)
        return
      }
      if(![decrease,increase,'Home','End'].includes(e.key)) return
      e.preventDefault();e.stopPropagation()
      const next=e.key==='Home'?base:e.key==='End'?max:clamp(value+(e.key===decrease?-1:1)*(e.shiftKey?32:8))
      if(next!==value)save(next)
    }}
    onPointerDown={e=>{
      if(e.button!==0 || !e.isPrimary || drag.current)return
      const handle=e.currentTarget,cell=handle.closest('th'),table=cell?.closest('table'),scroll=table?.parentElement
      if(!cell||!table||!scroll||table.dataset.resizing)return
      const rect=cell.getBoundingClientRect(),start=horizontal?cell.offsetHeight:cell.offsetWidth
      const scale=(horizontal?rect.height:rect.width)/start || 1
      drag.current={pointer:e.pointerId,origin:horizontal?e.clientY:e.clientX,start,scale,initial:value,next:value,moved:false,handle,table,minWidth:table.style.minWidth}
      e.preventDefault();e.stopPropagation()
      table.dataset.resizing=horizontal?'height':'width'
      handle.dataset.resizing='true'
      // Keep the scroll origin stable when a column shrinks at the far right.
      if(!horizontal && scroll.scrollLeft>0)table.style.minWidth=(scroll.clientWidth+scroll.scrollLeft)+'px'
      handle.focus({preventScroll:true})
      handle.setPointerCapture(e.pointerId)
    }}
    onPointerMove={move}
    onPointerUp={e=>{if(drag.current?.pointer===e.pointerId){move(e);finish(false)}}}
    onPointerCancel={e=>{if(drag.current?.pointer===e.pointerId)finish(true)}}
    onLostPointerCapture={e=>{if(drag.current?.pointer===e.pointerId)finish(true)}}
  />
}
