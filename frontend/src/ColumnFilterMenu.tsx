import {getLanguage, systemText, tr} from './i18n'
import {api} from './api'
import {tableDisplay} from './planMessages'
import {useEffect, useLayoutEffect, useRef, useState} from 'react'
import {createPortal} from 'react-dom'
import {X} from 'lucide-react'
import './column-filter.css'

type Column = {key:string; label:string; type:string}
type Props = {
  column:Column; anchor:HTMLButtonElement; optionsPath:string; filters:Record<string,any>; revision:number; rule:Record<string,any>
  sortDirection?:string; onClose:()=>void; onApply:(rule:Record<string,unknown>|null)=>void; onSort:(dir:'asc'|'desc'|null)=>void
}
const numericOps = [['range','介于（含边界）'],['eq','等于'],['ne','不等于'],['gt','大于'],['ge','大于或等于'],['lt','小于'],['le','小于或等于']]
const textOps = [['contains','包含'],['not_contains','不包含'],['eq','等于'],['ne','不等于'],['starts','开头是'],['ends','结尾是']]
const blankOps = [['only','为空'],['exclude','不为空']]

export function describeFilter(key:string,rule:Record<string,any>):string{
  if(rule.conditions)return rule.conditions.map((part:Record<string,any>)=>describeFilter(key,part)).join(rule.join==='or'?tr(' 或 ',' or '):tr(' 且 ',' and '))
  if(rule.values){
    if(!rule.values.length)return tr('未选值','No values')
    if(rule.values.length>2)return tr(`已选 ${rule.values.length} 项`,`${rule.values.length} selected`)
    return rule.values.map((v:string)=>v===''?systemText('（空白）'):
      key==='replacement_rate'?String(Number((Number(v)*100).toPrecision(12)))+'%':
      ['local_abc','material_abc'].includes(key)?v.toUpperCase():tableDisplay(key,v)).join(' / ')
  }
  if(rule.blank)return systemText(rule.blank==='only'?'为空':'不为空')
  if(rule.min!=null||rule.max!=null)return (rule.min!=null?'≥ '+rule.min:'')+(rule.min!=null&&rule.max!=null?' · ':'')+(rule.max!=null?'≤ '+rule.max:'')
  const label=[...textOps,...numericOps].find(([op])=>op===(rule.op||'contains'))?.[1]||''
  return [systemText(label),String(rule.term??rule.contains??'')].join(' ')
}

type Option = {value:string; label:string; count:number}
type Condition={op:string;term:string;min:string;max:string;lang:string}
function ConditionFields({condition,update,numeric,unit}:{condition:Condition;update:(value:Partial<Condition>)=>void;numeric:boolean;unit:string}){
  const {op,term,min,max}=condition
  return <div className="filter-condition">
    <select aria-label={systemText("筛选条件")} value={op} onChange={e=>update({op:e.target.value})}>
      {[...(numeric?numericOps:textOps),...blankOps].map(([key,label])=><option key={key} value={key}>{systemText(label)}</option>)}
    </select>
    {op==='range'?<div className="filter-range"><label>{systemText("下限")}{unit}<input type="number" step="any" value={min} onChange={e=>update({min:e.target.value})}/></label>
      <label>{systemText("上限")}{unit}<input type="number" step="any" value={max} onChange={e=>update({max:e.target.value})}/></label></div>
    :!['only','exclude'].includes(op)&&<input aria-label={numeric?systemText("比较值")+unit:systemText("筛选文字")} placeholder={numeric?systemText("数值")+unit:systemText("输入文字")} type={numeric?'number':'text'} step={numeric?'any':undefined}
      value={term} maxLength={200} onChange={e=>update({term:e.target.value,lang:getLanguage()})}/>}
  </div>
}
export default function ColumnFilterMenu({column, anchor, optionsPath, filters, revision, rule, sortDirection, onClose, onApply,onSort}:Props){
  const menu = useRef<HTMLFormElement>(null)
  const isNumeric = column.type === 'number'
  const isEnum = column.type === 'enum'
  const percent = column.key === 'replacement_rate'
  function display(value:unknown){
    if (value == null || value === '') return ''
    if (!percent) return String(value)
    return String(value).endsWith('%') ? String(value).slice(0,-1) : String(Number((Number(value)*100).toPrecision(12)))
  }
  function condition(raw:Record<string,any>):Condition{
    return {op:raw.blank||raw.op||(isNumeric?'range':'contains'),term:display(raw.term??raw.contains),min:display(raw.min),max:display(raw.max),lang:raw.lang||getLanguage()}
  }
  const [conditions,setConditions]=useState<Condition[]>(()=>(rule.conditions||[rule]).map(condition))
  const [join,setJoin]=useState(rule.join||'and')
  const [choice,setChoice] = useState<string[]|null>(rule.values ?? null)
  const [search,setSearch] = useState('')
  const [error,setError] = useState('')
  const [mode,setMode]=useState(rule.conditions||rule.op||rule.blank||rule.min!=null||rule.max!=null||rule.contains?'condition':'values')
  const [limit,setLimit]=useState(100)
  const [options,setOptions]=useState<Option[]>([])
  const [loading,setLoading]=useState(true)
  const [loadError,setLoadError]=useState('')
  const [retry,setRetry]=useState(0)
  const [keepOthers,setKeepOthers]=useState(false)
  useEffect(()=>{
    const controller=new AbortController()
    setLoading(true);setLoadError('');setOptions([])
    api(optionsPath,filters,'POST',undefined,controller.signal).then(result=>{
      if(!controller.signal.aborted){setOptions(result.options);setLoading(false)}
    }).catch(err=>{if(!controller.signal.aborted){setLoadError(err.message);setLoading(false)}})
    return ()=>controller.abort()
  },[optionsPath,filters,revision,retry])
  const optionLabel=(opt:Option)=>!opt.value?systemText('（空白）'):percent?display(opt.value)+'%':tableDisplay(column.key,opt.label)
  const needle=search.trim().toLocaleLowerCase()
  const found=options.filter(opt=>optionLabel(opt).toLocaleLowerCase().includes(needle)||(!percent&&opt.value.includes(needle)))
  const checked=new Set(choice ?? options.map(opt=>opt.value))
  const allFound=found.length>0&&found.every(opt=>checked.has(opt.value))
  function toggle(changes:string[],on:boolean){
    const next=new Set(checked)
    for(const value of changes){if(on)next.add(value);else next.delete(value)}
    setChoice([...next])
  }
  useLayoutEffect(()=>{
    const el=menu.current
    if(!el)return
    function position(){
      if(!el)return
      const rect=anchor.getBoundingClientRect(),margin=8
      const left=Math.min(window.innerWidth-el.offsetWidth-margin,Math.max(rect.right-el.offsetWidth,margin))
      const top=rect.bottom+el.offsetHeight+margin<=window.innerHeight ? rect.bottom+4
        : Math.max(margin,Math.min(rect.top-el.offsetHeight-4,window.innerHeight-el.offsetHeight-margin))
      el.style.left=Math.max(margin,left)+'px'
      el.style.top=top+'px'
    }
    position()
    const resize=new ResizeObserver(position)
    resize.observe(el)
    window.addEventListener('resize',position)
    window.addEventListener('scroll',position,true)
    return ()=>{resize.disconnect();window.removeEventListener('resize',position);window.removeEventListener('scroll',position,true)}
  },[anchor])
  useEffect(()=>{
    menu.current?.querySelector<HTMLElement>('input:not([type=checkbox]),select')?.focus({preventScroll:true})
  },[])
  useEffect(()=>{
    function dismiss(e:Event){
      if(e.target instanceof Node && !menu.current?.contains(e.target) && !anchor.contains(e.target))onClose()
    }
    document.addEventListener('pointerdown',dismiss)
    document.addEventListener('focusin',dismiss)
    return ()=>{document.removeEventListener('pointerdown',dismiss);document.removeEventListener('focusin',dismiss)}
  },[anchor,onClose])
  function close(){anchor.focus({preventScroll:true});onClose()}
  function apply(){
    const numberValue=(s:string)=>percent?s+'%':s
    let next:Record<string,unknown>|null=null
    if(mode==='values'){
      if(loading||loadError)return
      const selected=needle&&!keepOthers?found.filter(opt=>checked.has(opt.value)).map(opt=>opt.value):[...checked]
      if(needle||choice!==null)next={values:selected}
    }else{
      const rules:Record<string,unknown>[]=[]
      for(const {op,min,max,term,lang} of conditions){
        if(op==='only'||op==='exclude')rules.push({blank:op})
        else if(op==='range'){
          if(min!==''&&max!==''&&Number(min)>Number(max)){setError(systemText('下限不能大于上限'));return}
          if(min!==''||max!=='')rules.push({...(min!==''?{min:numberValue(min)}:{}),...(max!==''?{max:numberValue(max)}:{})})
        }else if(term.trim()){
          const english=lang==='en'&&['advice','attention'].includes(column.key)
          rules.push({op,term:isNumeric?numberValue(term):term.trim(),...(english?{lang:'en'}:{})})
        }
      }
      next=rules.length===2?{join,conditions:rules}:rules[0]||null
    }
    anchor.focus({preventScroll:true})
    onApply(next)
  }
  const unit=percent?(getLanguage()==='en'?' (%)':'（%）'):''
  return createPortal(<form className="column-filter-menu" ref={menu} role="dialog" aria-label={systemText("筛选 ")+systemText(column.label)}
    onSubmit={e=>{e.preventDefault();apply()}} onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();close()}}}>
    <div className="column-filter-heading"><strong>{systemText(column.label)}</strong><button type="button" className="icon-button" aria-label={systemText("关闭筛选")} onClick={close}><X size={15}/></button></div>
    <div className="filter-sort">{(['asc','desc'] as const).map(dir=><button type="button" key={dir} aria-pressed={sortDirection===dir} onClick={()=>{anchor.focus({preventScroll:true});onSort(dir)}}>{dir==='asc'?'↑ ':'↓ '}{systemText(dir==='asc'?'升序':'降序')}</button>)}
      {sortDirection&&<button type="button" onClick={()=>{anchor.focus({preventScroll:true});onSort(null)}}>{tr('清除排序','Clear sort')}</button>}
    </div>
    {!isEnum&&<div className="filter-modes" role="group" aria-label={tr('筛选方式','Filter mode')}>
      <button type="button" aria-pressed={mode==='values'} onClick={()=>setMode('values')}>{tr('按值','By value')}</button>
      <button type="button" aria-pressed={mode==='condition'} onClick={()=>setMode('condition')}>{isNumeric?tr('数字条件','Number filters'):tr('文本条件','Text filters')}</button>
    </div>}
    {mode==='values' ? <>
      <input aria-label={systemText("查找筛选选项")} placeholder={systemText("查找选项")} value={search} onChange={e=>{setSearch(e.target.value);setLimit(100)}}/>
      <label className="filter-check select-values"><input type="checkbox" disabled={!found.length} checked={allFound}
        ref={el=>{if(el)el.indeterminate=!allFound&&found.some(opt=>checked.has(opt.value))}}
        onChange={e=>{if(!needle&&e.target.checked)setChoice(null);else toggle(found.map(opt=>opt.value),e.target.checked)}}/>{needle?systemText("选择搜索结果"):systemText("全选")}</label>
      <div className="filter-choices" aria-busy={loading}>{found.slice(0,limit).map(opt=><label key={opt.value} className="filter-check">
        <input type="checkbox" checked={checked.has(opt.value)} onChange={e=>toggle([opt.value],e.target.checked)}/><span>{optionLabel(opt)}</span><small>{opt.count}</small></label>)}
        {found.length>limit&&<button type="button" className="text-button" onClick={()=>setLimit(limit+100)}>{tr('显示更多','Show more')}</button>}
        {loading?<span className="muted">{tr('正在读取…','Loading…')}</span>:loadError?<div role="alert">{loadError} <button type="button" className="text-button" onClick={()=>setRetry(retry+1)}>{tr('重试','Retry')}</button></div>
          :found.length===0&&<span className="muted">{systemText("没有匹配的选项")}</span>}</div>
      {needle&&choice!==null&&<label className="filter-check"><input type="checkbox" checked={keepOthers} onChange={e=>setKeepOthers(e.target.checked)}/>{tr('保留其他已选值','Keep other selected values')}</label>}
    </> : <>
      {conditions.map((c,index)=><div key={index} className="filter-condition">
        {index===1&&<div className="filter-join"><select aria-label={tr('条件关系','Combine conditions')} value={join} onChange={e=>setJoin(e.target.value)}><option value="and">{tr('并且','And')}</option><option value="or">{tr('或者','Or')}</option></select>
          <button type="button" className="text-button" onClick={()=>setConditions(conditions.slice(0,1))}>{tr('移除条件','Remove condition')}</button></div>}
        <ConditionFields condition={c} numeric={isNumeric} unit={unit} update={change=>{setError('');setConditions(old=>old.map((item,n)=>n===index?{...item,...change}:item))}}/>
      </div>)}
      {conditions.length===1&&<button type="button" className="text-button" onClick={()=>setConditions([...conditions,condition({})])}>{tr('添加第二个条件','Add a second condition')}</button>}
    </>}
    {error&&<small role="alert" className="text-coral">{error}</small>}
    <div className="column-filter-actions"><button type="button" className="text-button" onClick={()=>{anchor.focus({preventScroll:true});onApply(null)}}>{systemText("清除此列筛选")}</button>
      <button type="submit" className="primary compact" disabled={mode==='values'&&(loading||!!loadError)}>{systemText("应用筛选")}</button></div>
  </form>,document.body)
}
