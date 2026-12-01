import {useLayoutEffect,useRef,useState,type ReactNode} from 'react'
import {columnLabel,type Entry} from './catalogFields'
import {systemText} from './i18n'

export type ListPosition = {
  query:string;page:number;anchor:string;offset:number;top:number;left:number;current:string
}
export const emptyPosition = ():ListPosition => ({query:'',page:1,anchor:'',offset:0,top:0,left:0,current:''})

export function CatalogRows({columns,rows,position,actions}:{
  columns:string[];rows:Entry[];position:ListPosition;actions?:(row:Entry)=>ReactNode
}){
  const scroller=useRef<HTMLDivElement>(null)
  const head=useRef<HTMLTableSectionElement>(null),body=useRef<HTMLTableSectionElement>(null)
  const [current,setCurrent]=useState(position.current)

  function remember(preferred?:HTMLTableRowElement){
    if(!scroller.current||!head.current||!body.current)return
    const bounds=scroller.current.getBoundingClientRect()
    const top=bounds.top+head.current.offsetHeight
    const bottom=bounds.bottom
    const visible=(row:HTMLTableRowElement)=>{
      const rect=row.getBoundingClientRect()
      return rect.bottom>top&&rect.top<bottom
    }
    const items=Array.from(body.current.rows)
    const row=preferred||items.find(r=>r.dataset.id===position.current&&visible(r))||items.find(visible)
    position.top=scroller.current.scrollTop
    position.left=scroller.current.scrollLeft
    if(row){
      position.anchor=row.dataset.id||''
      position.offset=row.getBoundingClientRect().top-top
    }
  }

  useLayoutEffect(()=>{
    const box=scroller.current,header=head.current,tbody=body.current
    if(!box||!header||!tbody)return
    const anchor=Array.from(tbody.rows).find(r=>r.dataset.id===position.anchor)
    box.scrollLeft=position.left
    if(anchor){
      box.scrollTop+=anchor.getBoundingClientRect().top-box.getBoundingClientRect().top-header.offsetHeight-position.offset
    }else{
      box.scrollTop=position.top
    }
    if(!rows.some(row=>row.id===position.current))position.current=''
    setCurrent(position.current)
    remember()
  },[rows,position])

  function choose(row:HTMLTableRowElement){
    position.current=row.dataset.id||''
    setCurrent(position.current)
    remember(row)
  }
  return <div className="catalog-scroll" ref={scroller} tabIndex={0} onScroll={()=>remember()}>
    <table className="catalog-table"><thead ref={head}><tr>
      {columns.map(column=><th key={column} scope="col">{columnLabel(column)}</th>)}
      {actions&&<th className="catalog-actions">{systemText('操作')}</th>}
    </tr></thead><tbody ref={body}>
      {rows.map(row=><tr key={row.id} data-id={row.id} aria-current={current===row.id?'true':undefined}
        onClick={e=>choose(e.currentTarget)} onFocusCapture={e=>choose(e.currentTarget)}>
        {columns.map(column=><td key={column}>{String(row.values[column]??'')}</td>)}
        {actions&&<td className="catalog-actions">{actions(row)}</td>}
      </tr>)}
    </tbody></table>
  </div>
}
