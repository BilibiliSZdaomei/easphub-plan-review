import {useState} from 'react'
import {tr} from './i18n'

export type AdjustedQuantity = {row:number; material_code:string; sea:string|null; adjusted:string}

type Props = {
  changes:AdjustedQuantity[]
  selected:Set<number>|null
  onChange:(rows:Set<number>)=>void
  disabled:boolean
}

export default function ImportQuantityChoice({changes,selected,onChange,disabled}:Props) {
  const [page,setPage]=useState(0)
  const pageSize=8
  const [q,setQ]=useState(''),[scope,setScope]=useState('all')
  const list=changes.filter(c=>c.material_code.toLowerCase().includes(q.trim().toLowerCase())&&(scope==='all'||!!selected?.has(c.row)===(scope==='yes')))
  const totalPages=Math.ceil(list.length/pageSize)
  const shown=Math.min(page,Math.max(0,totalPages-1))
  const all=selected?.size===changes.length
  const none=selected?.size===0

  function toggle(row:number) {
    const next=new Set(selected??[])
    if (next.has(row)) next.delete(row)
    else next.add(row)
    onChange(next)
  }

  return <section className="import-quantity-choice" aria-label={tr('选择申报数量','Choose declared quantities')}>
    <strong>{tr(`${changes.length} 行有不同的调整后计划`,`${changes.length} rows have different revised quantities`)}</strong>
    <p>{tr('采用的调整量将作为本次申报的海运数量。','Selected revised quantities become the declared sea quantities.')}</p>
    <div className="quantity-choice-actions">
      <button type="button" className={none?'primary':'secondary'} aria-pressed={none} disabled={disabled} onClick={()=>onChange(new Set())}>{tr('沿用海运计划','Keep sea plan')}</button>
      <button type="button" className={all?'primary':'secondary'} aria-pressed={all} disabled={disabled} onClick={()=>onChange(new Set(changes.map(change=>change.row)))}>{tr('采用全部调整量','Use all revisions')}</button>
    </div>
    <details><summary>{tr('逐行选择','Choose by row')}{selected!==null&&tr(` · 已采用 ${selected.size}/${changes.length} 行`,` · ${selected.size}/${changes.length} selected`)}</summary>
      <div className="qa-amounts"><input type="search" placeholder={tr('查找物料号','Material number')} aria-label={tr('筛选调整量','Filter revisions')} value={q} onChange={e=>{setQ(e.target.value);setPage(0)}}/><select aria-label={tr('采纳状态','Adoption status')} value={scope} onChange={e=>{setScope(e.target.value);setPage(0)}}><option value="all">{tr('全部差异','All changes')}</option><option value="yes">{tr('已采用','Adopted')}</option><option value="no">{tr('未采用','Not adopted')}</option></select><span>{list.length} {tr('行','rows')}</span></div>
      <table><thead><tr><th>{tr('采用','Use')}</th><th>{tr('原表行','Source row')}</th><th>{tr('物料号','Material number')}</th><th>{tr('海运计划','Sea plan')}</th><th>{tr('调整后计划','Revised plan')}</th></tr></thead>
        <tbody>{list.slice(shown*pageSize,(shown+1)*pageSize).map(change=><tr key={change.row}>
          <td><input type="checkbox" aria-label={tr('采用调整量','Use revision')+' '+change.material_code} disabled={disabled} checked={selected?.has(change.row)??false} onChange={()=>toggle(change.row)}/></td>
          <td>{change.row}</td><td>{change.material_code}</td><td>{change.sea||tr('留空','Blank')}</td><td>{change.adjusted}</td>
        </tr>)}</tbody></table>
      {totalPages>1&&<div className="quantity-choice-pages"><button type="button" className="text-button" disabled={shown===0} onClick={()=>setPage(shown-1)}>{tr('上一页','Previous')}</button><span>{shown+1} / {totalPages}</span><button type="button" className="text-button" disabled={shown+1>=totalPages} onClick={()=>setPage(shown+1)}>{tr('下一页','Next')}</button></div>}
    </details>
  </section>
}
