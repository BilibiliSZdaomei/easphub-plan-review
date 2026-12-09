import {ReactNode,useRef,useState} from 'react'
import {Modal,Notice} from './ui'
import ReviewPendingLabel from './ReviewPendingLabel'
import {systemText,tr} from './i18n'

type Props = {
  title:string; confirmLabel:string; children:ReactNode; close:()=>void
  remove:(key:string)=>Promise<void>; refresh:()=>void
}

export default function RemovalDialog({title,confirmLabel,children,close,remove,refresh}:Props){
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[stale,setStale]=useState(false)
  const submitting=useRef(false),key=useRef<string|null>(null)
  const dismiss=()=>{if(!submitting.current)close()}
  async function confirm(){
    if(submitting.current||stale)return
    submitting.current=true
    setBusy(true);setError('')
    try {
      key.current??=crypto.randomUUID()
      await remove(key.current)
    } catch(e:any) {
      setError(e.message)
      setStale([403,404,409].includes(e.status))
    } finally {submitting.current=false;setBusy(false)}
  }
  return <Modal title={title} onClose={dismiss} closeDisabled={busy}><div className="modal-body">
    {children}
    {error&&<Notice tone="error" message={error}/>}
    <div className="modal-actions">
      <button type="button" className="secondary" disabled={busy} onClick={dismiss}>{systemText('取消')}</button>
      {stale?<button type="button" className="secondary" onClick={refresh}>{tr('重新加载','Reload')}</button>
        :<button type="button" className="primary removal-confirm" disabled={busy} aria-busy={busy||undefined} onClick={confirm}><ReviewPendingLabel busy={busy} waiting={tr('正在处理…','Processing…')}>{confirmLabel}</ReviewPendingLabel></button>}
    </div>
  </div></Modal>
}
