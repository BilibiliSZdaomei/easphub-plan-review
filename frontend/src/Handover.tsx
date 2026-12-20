import {useEffect,useState} from 'react'
import {api,labels} from './api'
import {tr} from './i18n'
import {Modal, Notice} from './ui'
import type {ProfileUser} from './PersonalAccount'

type Person=ProfileUser & {active:boolean}
export type Work={id:string;title:string;owner:string;number:string;state:string;reviewer:string|null;
  warehouse:string;outstanding:number;token:string}
export default function Handover({source,people,close,done}:{
  source:Person;people:Person[];close:()=>void;done:(n:number)=>void
}){
  const [work,setWork]=useState<Work[]>()
  const [selected,setSelected]=useState<string[]>([])
  const [to,setTo]=useState(''),[reason,setReason]=useState('')
  const [busy,setBusy]=useState(false),[error,setError]=useState('')
  useEffect(()=>{
    const request=new AbortController()
    api<Work[]>('/user-handover?source='+encodeURIComponent(source.id),undefined,'GET',undefined,request.signal)
      .then(setWork).catch(e=>{if(!request.signal.aborted)setError(e.message)})
    return ()=>request.abort()
  },[source.id])
  const picked=work?.filter(w=>selected.includes(w.id))||[]
  const eligible=people.filter(p=>p.active&&p.id!==source.id&&picked.every(w=>
    p.warehouses.includes(w.warehouse)&&p.id!==w.reviewer))
  const valid=!!picked.length&&picked.length<=200&&eligible.some(p=>p.id===to)&&!!reason.trim()
  async function submit(){
    if(!valid||busy)return
    if(!window.confirm(tr('确认移交所选计划及其未结下单任务？','Transfer the selected plans and open orders?')))return
    setBusy(true);setError('')
    try{
      const data=await api('/users/'+source.id+'/handover',{target:to,reason,
        plans:Object.fromEntries(picked.map(w=>[w.id,w.token]))})
      done(data.count)
    }catch(e:any){setError(e.message)}finally{setBusy(false)}
  }
  return <Modal title={tr('计划交接','Plan handover')+' · '+source.name} wide closeDisabled={busy} onClose={close}>
    <div className="modal-body">
      {error&&<Notice message={error} tone="error"/>}
      {!work?.length?<p>{work?tr('无未结计划','No open plans'):tr('读取中…','Loading…')}</p>:<>
        <label className="check-row"><input type="checkbox" checked={selected.length===Math.min(work.length,200)}
          onChange={e=>setSelected(e.target.checked?work.slice(0,200).map(w=>w.id):[])}/>
          {tr('全选（最多 200 份）','Select up to 200')} · {picked.length} / {work.length}</label>
        <div className="table-scroll" style={{maxHeight:'38vh'}}><table>
          <thead><tr><th>{tr('计划','Plan')}</th><th>{tr('仓库','Warehouse')}</th><th>{tr('状态','State')}</th>
          <th>{tr('下单未结行','Open lines')}</th></tr></thead>
          <tbody>{work.map(w=><tr key={w.id}><td><label className="check-row"><input type="checkbox"
            checked={selected.includes(w.id)} onChange={e=>setSelected(e.target.checked?[...selected,w.id]:selected.filter(i=>i!==w.id))}/>
            <span>{w.title}<br/>{w.number}</span></label></td><td>{w.warehouse}</td>
            <td>{labels[w.state]||w.state}</td><td>{w.outstanding}</td></tr>)}</tbody>
        </table></div>
        <div className="form-grid">
          <label>{tr('接手人','New owner')}<select value={eligible.some(p=>p.id===to)?to:''} onChange={e=>setTo(e.target.value)}>
            <option value="">{tr('请选择有对应仓库权限的人员','Select an eligible user')}</option>
            {eligible.map(p=><option key={p.id} value={p.id}>{p.name} · {p.username}</option>)}
          </select></label>
          <label>{tr('交接原因','Reason')}<input maxLength={200} value={reason} onChange={e=>setReason(e.target.value)}/></label>
        </div>
      </>}
    </div>
    <div className="modal-actions"><button className="secondary" disabled={busy} onClick={close}>{tr('取消','Cancel')}</button>
      <button className="primary" disabled={!valid||busy} onClick={submit}>{tr('确认移交','Transfer')} · {picked.length}</button>
    </div>
  </Modal>
}
