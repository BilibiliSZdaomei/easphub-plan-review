import { tr, systemText } from './i18n'
import { planMessage } from './planMessages'
import { useEffect, useRef, useState, useMemo } from 'react'
import './plan/alert-groups.css'
import { ChevronDown, ChevronLeft, ChevronRight, CircleAlert } from 'lucide-react'
import { api, flagLabels } from './api'
import { Modal, Notice, Busy, useFormExit } from './ui'
import { FreightLine, QuantityChecks, type Totals, type Checks } from './QuantityImpact'
import ReviewPendingLabel from './ReviewPendingLabel'

type IssueRow = {
  id: string
  material_code: string
  material_name: string
  issues: { message: string }[]
  flags: string[]
}
type SubmissionRecipients = { options: { value: string; name: string | null }[]; default: string }
export type Report = {
  pool_names?: string[]
  pool_hash?: string
  warehouse: string
  period: string
  number: string
  quantities: Totals
  checks: Checks
  approved_checks?: Checks
  approved_quantities?: Totals
  returned_quantities?: Totals
  revision: number
  total: number
  unreviewed: number
  approval_blocked: boolean
  reviewed_approved: number
  reviewed_exception: number
  unreviewed_exception: number
  exception_approved: number
  rejected: number
  affected_count: number
  error_rows: number
  air_rows: number
  rows: IssueRow[]
  issue_hash: string
  submission_recipients?: SubmissionRecipients
}

function IssueList({
  report,
  submitting,
  disabled,
  onItem,
}: {
  report: Report
  submitting: boolean
  disabled: boolean
  onItem: (row: string, ids: string[]) => void
}) {
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const query = search.trim().toLowerCase()
  const [category, setCategory] = useState('')
  const { groups, candidates } = useMemo(() => {
    const groups = new Map<string, number>()
    const candidates = report.rows
      .filter((row) => !query || (row.material_code + ' ' + row.material_name).toLowerCase().includes(query))
      .map((row) => {
        const tags = new Set([...row.issues.map((i) => i.message), ...row.flags.map((f) => 'flag:' + f)])
        tags.forEach((tag) => groups.set(tag, (groups.get(tag) || 0) + 1))
        return { row, tags }
      })
    return { groups: [...groups].sort((a, b) => b[1] - a[1]), candidates }
  }, [query, report.rows])
  const matches = candidates.filter((item) => !category || item.tags.has(category)).map((item) => item.row)
  const [expanded, setExpanded] = useState(false)
  const label = (value: string) =>
    value.startsWith('flag:') ? flagLabels[value.slice(5)] || value.slice(5) : planMessage(value)
  const size = 20
  const pages = Math.max(1, Math.ceil(matches.length / size))
  const position = Math.min(page, pages)
  const start = (position - 1) * size
  return (
    <details className="confirmation-issues">
      <summary>
        <CircleAlert size={16} aria-hidden="true" />
        <strong>
          {tr(report.affected_count + ' 行有审核提醒', report.affected_count + ' rows with alerts')}
        </strong>
        <span>
          {submitting ? tr('可继续提交', 'You can still submit') : tr('可继续终审', 'You can still finalize')}
        </span>
        <span className="confirm-toggle">
          <span className="show-alerts">{tr('查看提醒', 'View alerts')}</span>
          <span className="hide-alerts">{tr('收起提醒', 'Hide alerts')}</span>
          <ChevronDown size={14} />
        </span>
      </summary>
      {report.rows.length > 1 && (
        <div className="list-toolbar">
          <input
            type="search"
            aria-label={systemText('搜索提醒物料')}
            placeholder={systemText('搜索物料号或名称')}
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setCategory('')
              setPage(1)
            }}
          />
        </div>
      )}
      {groups.length > 0 && (
        <div role="group" className="alert-groups" aria-label={tr('提醒原因', 'Alert reasons')}>
          <button
            type="button"
            aria-pressed={!category}
            onClick={() => {
              setCategory('')
              setPage(1)
            }}
          >
            {tr('全部', 'All')} <b>{candidates.length}</b>
          </button>
          {groups
            .filter(([key], idx) => expanded || idx < 5 || key === category)
            .map(([key, count]) => (
              <button
                key={key}
                type="button"
                aria-pressed={category === key}
                onClick={() => {
                  setCategory(category === key ? '' : key)
                  setPage(1)
                }}
              >
                {label(key)}
                <b>{count}</b>
              </button>
            ))}
          {groups.length > 5 && (
            <button type="button" onClick={() => setExpanded(!expanded)}>
              {expanded ? tr('收起', 'Less') : tr('更多原因', 'More reasons')}
            </button>
          )}
          <small>
            {tr(
              '同一行可能有多个提醒。筛选仅影响查看，提交范围不变。',
              'Rows can have several alerts. Filters only change this list.',
            )}
          </small>
        </div>
      )}
      <div key={position}>
        {matches.slice(start, start + size).map((row) => (
          <article key={row.id}>
            <button
              type="button"
              className="text-button"
              aria-label={systemText('处理 ') + row.material_code}
              disabled={disabled}
              onClick={() =>
                onItem(
                  row.id,
                  matches.map((item) => item.id),
                )
              }
            >
              {row.material_code} · {row.material_name}
            </button>
            <p>{row.issues.map((i) => planMessage(i.message)).join(tr('；', '; '))}</p>
            {row.flags.length > 0 && <small>{row.flags.map((f) => flagLabels[f] || f).join(' · ')}</small>}
          </article>
        ))}
        {!matches.length && <p>{systemText('无匹配物料')}</p>}
      </div>
      {pages > 1 && (
        <footer className="table-footer">
          <span>
            {start + 1}–{Math.min(start + size, matches.length)} / {matches.length} {systemText('行')}
          </span>
          <div className="pagination">
            <button
              type="button"
              aria-label={systemText('上一页问题')}
              className="icon-button"
              disabled={position === 1}
              onClick={() => setPage(position - 1)}
            >
              <ChevronLeft size={16} />
            </button>
            <span>
              {position} / {pages}
            </span>
            <button
              type="button"
              aria-label={systemText('下一页问题')}
              className="icon-button"
              disabled={position === pages}
              onClick={() => setPage(position + 1)}
            >
              <ChevronRight size={16} />
            </button>
          </div>
        </footer>
      )}
    </details>
  )
}

export default function ConfirmationDialog({
  kind,
  ver,
  onClose,
  onConfirm,
  onItem,
  onChanged,
}: {
  onChanged: () => void
  onItem: (id: string, ids: string[]) => Promise<void>
  kind: string
  ver: any
  onClose: () => void
  onConfirm: (v: any) => Promise<any>
}) {
  const [report, setReport] = useState<Report | null>(null)
  const [recipient, setRecipient] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState<'confirm' | 'item' | null>(null)
  const busy = !!pending
  const saving = useRef(false)
  const leaveForm = useFormExit(!!reason, busy, onClose)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let active = true
    setReport(null)
    setRecipient('')
    setError('')
    api<Report>(
      '/versions/' + ver.id + '/confirmation?all=true&stage=' + (kind === 'submit' ? 'submit' : 'finalize'),
    )
      .then((result) => {
        if (!active) return
        if (kind === 'submit') {
          const list = result.submission_recipients
          if (!list?.options.some((option) => option.value === list.default)) {
            throw new Error(
              tr('暂时无法读取收件人，请重试。', 'Could not load the recipients. Please try again.'),
            )
          }
          setRecipient(list.default)
        }
        setReport(result)
      })
      .catch((e) => {
        if (active) setError(e.message)
      })
    return () => {
      active = false
    }
  }, [ver.id, ver.revision, kind, attempt])
  const submitting = kind === 'submit',
    rejecting = kind === 'rejectPlan',
    hasIssues = !!report && report.affected_count > 0
  const staleAction =
    !!report && (report.revision !== ver.revision || (!submitting && rejecting !== report.approval_blocked))
  const title = submitting
    ? tr('提交复审', 'Submit for review')
    : rejecting
      ? tr('整单不批准', 'Reject plan')
      : tr('整单通过', 'Approve plan')
  function close() {
    if (!saving.current) leaveForm()
  }
  async function editIssue(id: string, ids: string[]) {
    if (saving.current || busy || (reason && !window.confirm(systemText('放弃本次确认说明并处理物料？'))))
      return
    saving.current = true
    setPending('item')
    setError('')
    try {
      await onItem(id, ids)
    } catch (e: any) {
      setError(e.message)
    } finally {
      saving.current = false
      setPending(null)
    }
  }
  async function confirm(e: React.FormEvent) {
    e.preventDefault()
    if (saving.current || !report || staleAction || (submitting && !recipient)) return
    saving.current = true
    setPending('confirm')
    setError('')
    try {
      await onConfirm({
        revision: report.revision,
        issue_hash: report.issue_hash,
        reason,
        ...(submitting
          ? { recipient, pool_hash: report.pool_hash }
          : { outcome: rejecting ? 'REJECTED' : 'APPROVED' }),
      })
    } catch (e: any) {
      setError(e.message)
      if (e.status === 409 || (submitting && e.status === 422)) setReport(null)
    } finally {
      saving.current = false
      setPending(null)
    }
  }
  return (
    <Modal title={title} closeDisabled={busy} onClose={close} wide>
      <form className="modal-body plan-confirmation" onSubmit={confirm}>
        {error && <Notice message={error} tone="error" />}
        {!report ? (
          error ? (
            <button type="button" className="text-button" onClick={() => setAttempt((n) => n + 1)}>
              {tr('重新加载', 'Retry')}
            </button>
          ) : (
            <Busy />
          )
        ) : (
          <>
            {staleAction ? (
              <Notice message={systemText('行复审意见已更新，请返回明细重新选择结案方式。')} />
            ) : (
              <>
                <div className="qa-impact confirmation-scope">
                  <strong>
                    {submitting
                      ? tr('提交整份计划，共 ' + report.total + ' 行', 'Submit all ' + report.total + ' rows')
                      : rejecting
                        ? tr(
                            '整单不批准，全部 ' + report.total + ' 行均不执行',
                            'Reject the plan. None of the ' + report.total + ' rows will proceed.',
                          )
                        : tr(
                            '通过整份计划，共 ' +
                              report.total +
                              ' 行，含例外批准 ' +
                              report.exception_approved +
                              ' 行',
                            'Approve all ' +
                              report.total +
                              ' rows, including ' +
                              report.exception_approved +
                              ' by exception.',
                          )}
                  </strong>
                  {ver.total !== report.total && (
                    <p className="confirmation-filter">
                      {tr(
                        '当前筛选只显示 ' + ver.total + ' 行，本次操作仍覆盖全单。',
                        'The filter shows ' + ver.total + ' rows. This action applies to the entire plan.',
                      )}
                    </p>
                  )}
                  {rejecting && (
                    <>
                      <p>{tr('结案后不生成修改草稿。', 'No revision draft will be created.')}</p>
                      <p>
                        {tr(
                          '保留原意见，批准 ' +
                            report.reviewed_approved +
                            ' 行，不批准 ' +
                            report.rejected +
                            ' 行，未审 ' +
                            report.unreviewed +
                            ' 行。',
                          'Existing decisions are retained. ' +
                            report.reviewed_approved +
                            ' approved, ' +
                            report.rejected +
                            ' rejected, ' +
                            report.unreviewed +
                            ' pending.',
                        )}
                      </p>
                    </>
                  )}
                  {!submitting && !rejecting && report.unreviewed > 0 && (
                    <p className="confirmation-filter">
                      {tr(
                        '尚有 ' +
                          report.unreviewed +
                          ' 行未逐行复审。确认后将批量批准 ' +
                          (report.unreviewed - report.unreviewed_exception) +
                          ' 行、例外批准 ' +
                          report.unreviewed_exception +
                          ' 行。',
                        report.unreviewed +
                          ' rows have no individual decision. Confirming will approve ' +
                          (report.unreviewed - report.unreviewed_exception) +
                          ' of them in bulk and ' +
                          report.unreviewed_exception +
                          ' by exception.',
                      )}
                    </p>
                  )}
                  <div className="confirmation-meta">
                    <span>
                      {report.warehouse} · {report.period} · V{ver.seq}
                    </span>
                    <span>{report.number}</span>
                  </div>
                  {!rejecting && (
                    <FreightLine
                      data={report.quantities}
                      title={submitting ? tr('申报', 'Declared') : tr('本次放行', 'To release')}
                    />
                  )}
                  {!rejecting && <QuantityChecks data={report.checks} />}
                  <div className="confirmation-basis">
                    {ver.rule.name} · {ver.snapshot?.as_of || tr('本版基础数据', 'Version data')}
                  </div>
                </div>
                {submitting && (
                  <>
                    <label className="confirmation-recipient">
                      {tr('提交给', 'Send to')}
                      <select
                        value={recipient}
                        disabled={busy}
                        onChange={(e) => setRecipient(e.target.value)}
                      >
                        {report.submission_recipients?.options.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.value === 'all' ? tr('全部推送', 'All eligible reviewers') : option.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    {recipient === 'all' && (
                      <p>
                        {report.warehouse} ·{' '}
                        {report.pool_names?.join(' / ') ||
                          tr('本仓暂无可通知的复审员', 'No eligible reviewers for this warehouse')}
                      </p>
                    )}
                    {ver.seq > 1 && (
                      <small>
                        {tr('重提默认通知', 'Default recipient on resubmission')} ·{' '}
                        {report.submission_recipients?.options.find(
                          (o) => o.value === report.submission_recipients?.default,
                        )?.name || tr('全部推送', 'All eligible reviewers')}
                      </small>
                    )}
                  </>
                )}
                {!rejecting && ver.summary.PENDING > 0 && (
                  <Notice
                    message={ver.summary.PENDING + systemText(' 行尚缺基础数据，需人工核对。')}
                    tone="info"
                  />
                )}
                {!rejecting && hasIssues && (
                  <IssueList
                    key={report.issue_hash}
                    report={report}
                    submitting={submitting}
                    disabled={busy}
                    onItem={editIssue}
                  />
                )}
              </>
            )}
            {!staleAction && (
              <details>
                <summary>{systemText('添加备注（选填）')}</summary>
                <label>
                  {systemText('备注')}
                  <textarea
                    disabled={busy}
                    rows={2}
                    maxLength={2000}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                  />
                </label>
              </details>
            )}
          </>
        )}
        <div className="modal-actions">
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={staleAction ? onChanged : close}
          >
            {systemText('返回明细')}
          </button>
          <button
            className={rejecting ? 'primary reject-entire-plan' : 'primary'}
            disabled={busy || !report || staleAction || (submitting && !recipient)}
            aria-busy={pending === 'confirm' || undefined}
          >
            <ReviewPendingLabel
              busy={pending === 'confirm'}
              waiting={submitting ? tr('正在提交…', 'Submitting…') : tr('正在终审…', 'Finalizing…')}
            >
              {submitting
                ? systemText('确认提交')
                : rejecting
                  ? systemText('确认整单不批准')
                  : systemText('确认整单通过')}
            </ReviewPendingLabel>
          </button>
        </div>
      </form>
    </Modal>
  )
}
