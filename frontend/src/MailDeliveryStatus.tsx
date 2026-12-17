import { useState } from 'react'
import { Mail } from 'lucide-react'
import RefreshButton from './RefreshButton'
import { useRefreshQuery } from './useRefreshQuery'
import { date, fmt } from './api'
import { tr as t } from './i18n'

type MailStatus = {
  smtp_configured: boolean
  counts: Record<string, number>
  details?: {
    configuration_valid: boolean
    plan_link_available: boolean
    issues: { state: 'RETRY' | 'FAILED'; code: string; count: number; next_retry?: number }[]
    missing: { name: string; count: number }[]
    more_missing: boolean
  }
}

const reasons: Record<string, [string, string]> = {
  SMTP_CONFIG: [
    '发信配置异常，请检查地址、端口和连接方式',
    'Check the SMTP address, port and connection mode',
  ],
  SMTP_AUTH: ['认证失败，请联系管理员核对发信账号', 'Ask your administrator to check SMTP authentication'],
  SMTP_REJECTED: ['邮件被拒收，请核对收件地址和中继策略', 'Check the recipient address and relay policy'],
  SMTP_UNCERTAIN: [
    '回执不明确，已停止自动重发。请先核对邮件服务器记录，以免重复发送',
    'Delivery unconfirmed. Check relay logs before resending to avoid duplicates',
  ],
  SMTP_TEMPORARY: ['邮件服务暂时不可用，请检查网络和邮件服务', 'Check network and relay availability'],
  TEMPLATE_INVALID: ['邮件内容不完整，请核对原计划记录', 'Incomplete email data. Check the original plan'],
  OTHER: ['请联系管理员检查发信日志', 'Ask an administrator to check delivery logs'],
}

function breakdown(data: MailStatus) {
  const c = data.counts
  return [
    [t('待发送', 'Queued'), c.QUEUED ?? 0],
    [t('投递中', 'Sending'), (c.RUNNING ?? 0) + (c.SENDING ?? 0)],
    [t('等待重试', 'Retrying'), c.RETRY ?? 0],
    [t('待补邮箱', 'Missing email'), c.WAITING_EMAIL ?? 0],
    [t('已发送', 'Sent'), c.SENT ?? 0],
    [t('未确认或失败', 'Unconfirmed or failed'), c.FAILED ?? 0],
    [t('已取消', 'Cancelled'), c.CANCELLED ?? 0],
  ] as const
}

export default function MailDeliveryStatus() {
  const [open, setOpen] = useState(false)
  const { data, error, pending, refresh } = useRefreshQuery<MailStatus>(
    open ? '/mail-delivery/status?details=true' : null,
  )
  const details = data?.details
  const heading = error
    ? t('暂时无法读取', 'Unable to load delivery status')
    : !data
      ? t('正在读取…', 'Loading…')
      : !data.smtp_configured
        ? t('邮件服务未启用', 'Email disabled')
        : details?.configuration_valid === false
          ? t('请检查 SMTP 配置', 'Check SMTP settings')
          : t('已配置发信服务', 'SMTP configured')
  return (
    <details className="panel mail-status" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        <Mail size={16} />
        {t('邮件投递', 'Email delivery')}
      </summary>
      {open && (
        <div className="mail-status-body">
          <div className="mail-status-heading">
            <span>{heading}</span>
            <RefreshButton
              className="text-button"
              size={15}
              label={t('刷新邮件投递', 'Refresh email delivery')}
              onRefresh={refresh}
              pending={pending}
            />
          </div>
          {data && !error && (
            <>
              <dl>
                {breakdown(data).map(([label, count]) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>{fmt(count)}</dd>
                  </div>
                ))}
              </dl>
              {!data.smtp_configured && (
                <p>
                  {t(
                    '普通流转邮件保留在队列中。手动催单仅发站内提醒，自动超时提醒暂停。',
                    'Workflow emails stay queued. Manual reminders are in-app only. Timed reminders are paused.',
                  )}
                </p>
              )}
              {data.smtp_configured && details?.plan_link_available === false && (
                <p>
                  {t(
                    '未配置有效的平台链接，邮件将提示按计划编号查找。',
                    'No valid plan link configured. Emails include instructions to search by plan number.',
                  )}
                </p>
              )}
              {!!data.counts.WAITING_EMAIL && (
                <div className="mail-hint">
                  <strong>
                    {t('请在「人员与权限」补录通知邮箱', 'Add email addresses in People and permissions')}
                  </strong>
                  <div>
                    {details?.missing.map((row) => row.name + ' × ' + fmt(row.count)).join('、')}
                    {details?.more_missing ? ' …' : ''}
                  </div>
                  <span>
                    {t(
                      '补录后自动检查，只发送仍然有效的邮件。',
                      'Only relevant emails will be queued after the address is added.',
                    )}
                  </span>
                </div>
              )}
              {details?.issues.map((issue, index) => (
                <div className="mail-hint" key={issue.code + issue.state + index}>
                  <strong>
                    {issue.state === 'RETRY'
                      ? t('等待重试', 'Waiting to retry')
                      : t('已停止重试', 'No automatic retry')}{' '}
                    · {fmt(issue.count)}
                  </strong>
                  <div>{t(...(reasons[issue.code] || reasons.OTHER))}</div>
                  {issue.next_retry ? (
                    <small>
                      {issue.next_retry * 1000 > Date.now()
                        ? t('最早重试时间 ', 'Next retry ') +
                          date(new Date(issue.next_retry * 1000).toISOString())
                        : t('已到重试时间，等待后台处理', 'Due for retry by the worker')}
                    </small>
                  ) : null}
                </div>
              ))}
              <p>
                {t(
                  '按授权仓库累计。已发送表示邮件服务器已接收，无法确认收件人是否已读。',
                  'Totals for authorized warehouses. Sent means accepted by the relay. Read status is unknown.',
                )}
              </p>
            </>
          )}
        </div>
      )}
    </details>
  )
}
