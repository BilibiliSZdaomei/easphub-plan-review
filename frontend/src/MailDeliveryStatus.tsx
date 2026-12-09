import {useState} from 'react'
import {Mail} from 'lucide-react'
import RefreshButton from './RefreshButton'
import {useRefreshQuery} from './useRefreshQuery'
import {tr} from './i18n'

type MailStatus={smtp_configured:boolean;counts:Record<string,number>}
export default function MailDeliveryStatus(){
  const [open,setOpen]=useState(false)
  const {data,error,pending,refresh}=useRefreshQuery<MailStatus>(open?'/mail-delivery/status':null)
  return <details className="panel mail-status" onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary><Mail size={16}/>{tr('邮件投递','Email delivery')}</summary>
    {open&&<div className="mail-status-body">
      <div className="mail-status-heading"><span>{error?tr('暂时无法读取','Unable to load delivery status'):!data?tr('正在读取…','Loading…'):
        data.smtp_configured?tr('已配置 SMTP 发信服务','SMTP service configured'):tr('等待配置 SMTP 发信服务','SMTP setup pending')}</span>
        <RefreshButton className="text-button" size={15} label={tr('刷新邮件投递','Refresh email delivery')} onRefresh={refresh} pending={pending}/></div>
      {data&&<dl>{[
        [tr('待发送','Queued'),(data.counts.QUEUED??0)+(data.counts.RETRY??0)],
        [tr('投递中','Sending'),(data.counts.RUNNING??0)+(data.counts.SENDING??0)],
        [tr('待补邮箱','Missing email'),data.counts.WAITING_EMAIL??0],
        [tr('已发送','Sent'),data.counts.SENT??0],
        [tr('投递失败','Failed'),data.counts.FAILED??0],
        [tr('已取消','Cancelled'),data.counts.CANCELLED??0],
      ].map(([label,count])=><div key={label}><dt>{label}</dt><dd>{count}</dd></div>)}</dl>}
      {!!data?.counts.WAITING_EMAIL&&<p>{tr('到「人员与权限」补录收件邮箱，待发邮件会自动进入队列。','Add a notification email in People and permissions to queue waiting mail.')}</p>}
    </div>}
  </details>
}
