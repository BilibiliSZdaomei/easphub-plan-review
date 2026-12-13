import {useLayoutEffect,type RefObject} from 'react'

export function revealTableCell(control:HTMLElement) {
 const cell=control.closest<HTMLTableCellElement>('th,td'),table=cell?.closest('table'),scroll=table?.parentElement
 if(!cell || !table || !scroll || table.dataset.resizing || (cell.tagName==='TH'&&!control.matches(':focus-visible')) || scroll.scrollWidth<=scroll.clientWidth)return
 const header=table.tHead?.rows[0]
 if(!header)return
 const lastPinned=header.querySelector<HTMLTableCellElement>(table.dataset.pinName==='true'?'.material-col':table.dataset.pinCode==='true'?'.material-code-col':'.check-cell')
 const pinnedActions=table.dataset.pinActions==='true'&&table.dataset.reviewActions==='true'?header.querySelector<HTMLTableCellElement>('.review-actions'):null
 if((lastPinned&&cell.cellIndex<=lastPinned.cellIndex)||cell.cellIndex===pinnedActions?.cellIndex)return
 const port=scroll.getBoundingClientRect(),scale=port.width/scroll.offsetWidth
 const left=lastPinned?.getBoundingClientRect().right??port.left
 const right=pinnedActions?.getBoundingClientRect().left??(port.left+scroll.clientWidth*scale)
 if(right<=left)return
 const whole=cell.getBoundingClientRect()
 const target=whole.width<=right-left?whole:control.getBoundingClientRect()
 const delta=target.left<left?target.left-left:target.right>right?target.right-right:0
 if(Math.abs(delta)>0.5)scroll.scrollLeft+=delta/scale
}

// Keep the editor between the sticky header and the save controls. Both can
// move when validation arrives or the on-screen keyboard changes the viewport.
function keepVisible(grid:HTMLElement) {
 const field=document.activeElement
 if(!(field instanceof HTMLElement)||!grid.contains(field))return
 const quantity=field.closest('.plan-quantity')
 if(!quantity)return
 revealTableCell(field)
 const rect=grid.getBoundingClientRect()
 const editor=quantity.getBoundingClientRect()
 const header=grid.querySelector('thead')?.getBoundingClientRect().height??0
 const viewport=window.visualViewport
 const top=viewport?.offsetTop??0
 const bottom=top+(viewport?.height??window.innerHeight)
 if(rect.bottom<top||rect.top>bottom||!editor.height)return
 const delta=Math.max(0,editor.bottom+6-rect.top-grid.clientHeight)||Math.min(0,editor.top-rect.top-header-6)
 if(delta)grid.scrollTop+=delta
 const bar=grid.closest('.plan-view')?.querySelector('.save-bar')
 const limit=Math.min(bottom,bar?.getBoundingClientRect().top??bottom)-12
 const current=field.getBoundingClientRect()
 const shift=Math.max(0,current.bottom-limit)||Math.min(0,current.top-top-12)
 if(!shift)return
 const panel=grid.closest('.is-focused .plan-table-panel')
 if(panel)panel.scrollTop+=shift
 else window.scrollBy({top:shift,behavior:'instant'})
}

export function useQuantityNavigation(scroll:RefObject<HTMLDivElement|null>,editable:boolean,dirty:boolean){
 useLayoutEffect(()=>{
  if(!scroll.current||!editable)return
  const grid=scroll.current
  let frame=0
  function reveal(){
   cancelAnimationFrame(frame)
   frame=requestAnimationFrame(()=>keepVisible(grid))
  }
  function move(event:KeyboardEvent){
   const input=event.target
   if(event.key!=='Enter'||event.isComposing||event.defaultPrevented||event.altKey||event.ctrlKey||event.metaKey||
     !(input instanceof HTMLInputElement)||!input.matches('.quantity-input')||!input.validity.valid)return
   const cell=input.closest('td'),row=cell?.closest('tr')
   if(!cell||!row)return
   const next=event.shiftKey?row.previousElementSibling:row.nextElementSibling
   // Stay on this page and never skip a virtual row that is still loading.
   if(!(next instanceof HTMLTableRowElement)||!next.hasAttribute('data-material-row'))return
   const destination=next.cells[cell.cellIndex]?.querySelector<HTMLInputElement>('.quantity-input:enabled')
   if(!destination)return
   event.preventDefault()
   destination.focus({preventScroll:true})
   destination.select()
   keepVisible(grid)
  }
  const observer=new ResizeObserver(reveal)
  observer.observe(grid)
  const issues=grid.closest('.plan-table-panel')?.querySelector('.draft-issues')
  if(issues)observer.observe(issues)
  grid.addEventListener('keydown',move)
  grid.addEventListener('focusin',reveal)
  window.visualViewport?.addEventListener('resize',reveal)
  return ()=>{
   cancelAnimationFrame(frame)
   observer.disconnect()
   grid.removeEventListener('keydown',move)
   grid.removeEventListener('focusin',reveal)
   window.visualViewport?.removeEventListener('resize',reveal)
  }
 },[scroll,editable,dirty])
}
