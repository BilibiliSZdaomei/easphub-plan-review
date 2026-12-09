import type {ReactNode} from 'react'
import {LoaderCircle} from 'lucide-react'
import './review-feedback.css'

export default function ReviewPendingLabel({busy,waiting,children}:{busy:boolean;waiting:string;children:ReactNode}){
 return <span className="review-command-label" data-pending={busy||undefined}>
  <span className="review-command-idle" aria-hidden={busy||undefined}>{children}</span>
  <span className="review-command-wait" aria-hidden={!busy}><LoaderCircle size={15} aria-hidden="true"/>{waiting}</span>
 </span>
}
