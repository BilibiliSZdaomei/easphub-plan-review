import PageNavigator from './PageNavigator'
import { ArrowLeft, ArrowRight } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, formatReviewTime } from './api'
import { systemText, tr } from './i18n'
import MaterialTrail, { HandoffTimingNote, TrailDownload } from './MaterialTrail'
import type { Handoff, ReviewTotals } from './plan/workflow'
import './review-records.css'
import { ProgressStrip } from './ReviewProgress'
import { Modal, Notice } from './ui'

type Line = {
  id: string
  code: string
  name: string
  status: string
  reviewer?: string
  at?: string
  note?: string
}
type ReviewerTotal = {
  id: string
  name: string | null
  reviewed: number
  APPROVED: number
  EXCEPTION_APPROVED: number
  REJECTED: number
  RETURNED: number
}
type Page = {
  items: Line[]
  total: number
  page: number
  page_size: number
  progress: ReviewTotals
  transfers: Handoff[]
  reviewers: ReviewerTotal[]
  ambiguous_handoff?: boolean
}
const decisions: Record<string, [string, string]> = {
  PENDING: ['待复审', 'Pending'],
  APPROVED: ['批准', 'Approved'],
  BATCH_APPROVED: ['整批通过', 'Batch approved'],
  EXCEPTION_APPROVED: ['例外批准', 'Exception approved'],
  REJECTED: ['不批准', 'Rejected'],
  RETURNED: ['退回修改', 'Changes requested'],
}
function decision(value: string) {
  const pair = decisions[value]
  return pair ? tr(...pair) : value
}
type Version = { id: string; seq: number }

export default function ReviewLedger({
  version,
  seq,
  versions,
  latest,
  onClose,
}: {
  version: string
  seq: number
  versions: Version[]
  latest?: Handoff
  onClose: () => void
}) {
  const [selectedVersion, setVersion] = useState(version),
    [handoff, setHandoff] = useState('')
  const [transfers, setTransfers] = useState<Handoff[]>(latest ? [latest] : [])
  const [view, setView] = useState<'events' | 'state'>('events'),
    [code, setCode] = useState('')
  const visibleVersions = versions.filter((v) => v.seq <= seq)
  const at = transfers.find((h) => h.id === handoff)
  const scopeVersion = visibleVersions.find((v) => v.id === selectedVersion)
  const choose = (versionId: string, handoffId = '') => {
    if (versionId !== selectedVersion) setTransfers([])
    setVersion(versionId)
    setHandoff(handoffId)
    setCode('')
    setView('events')
  }
  function chooseValue(value: string) {
    if (visibleVersions.some((v) => v.id === value)) choose(value)
    else choose(selectedVersion, value)
  }
  function drillMaterial(material: string) {
    setCode(material)
    setView('events')
  }
  function drillHandoff(eventId: string, versionNo: number) {
    const round = visibleVersions.find((v) => v.seq === versionNo)
    if (round) choose(round.id, eventId)
  }
  return (
    <Modal title={tr('操作记录', 'Activity history')} wide onClose={onClose}>
      <div className="record-workspace ledger-workspace">
        <div className="record-toolbar">
          <select
            aria-label={tr('记录范围', 'Report scope')}
            value={handoff || selectedVersion}
            onChange={(e) => chooseValue(e.target.value)}
          >
            <optgroup label={tr('按版本', 'By version')}>
              {visibleVersions.map((v) => (
                <option key={v.id} value={v.id}>
                  {tr('截至第 ' + v.seq + ' 版', 'Through version ' + v.seq)}
                </option>
              ))}
            </optgroup>
            {(transfers.length > 0 || handoff) && (
              <optgroup
                label={tr(
                  '第 ' + scopeVersion?.seq + ' 版交接',
                  'Version ' + scopeVersion?.seq + ' handoffs',
                )}
              >
                {handoff && !at && <option value={handoff}>{tr('选中的交接', 'Selected handoff')}</option>}
                {transfers.map((h) => (
                  <option key={h.id} value={h.id}>
                    {formatReviewTime(h.at)} · {h.sender} → {h.recipient}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
          <TrailDownload version={selectedVersion} handoff={handoff} code={code} />
        </div>
        {code ? (
          <div className="trail-material-scope">
            <button type="button" className="text-button" onClick={() => setCode('')}>
              <ArrowLeft size={14} />
              {tr('全部物料', 'All materials')}
            </button>
            <strong>{code}</strong>
          </div>
        ) : (
          <div className="trail-views" role="group" aria-label={tr('查看内容', 'Activity view')}>
            <button type="button" aria-pressed={view === 'events'} onClick={() => setView('events')}>
              {tr('操作流水', 'Activity')}
            </button>
            <button
              type="button"
              aria-pressed={view === 'state'}
              disabled={!!at && !at.progress}
              onClick={() => setView('state')}
            >
              {handoff ? tr('交接时状态', 'Status at handoff') : tr('本版复审状态', 'Version review status')}
            </button>
          </div>
        )}
        {at && (
          <div className="handoff-caption">
            {at.sender}
            <ArrowRight size={13} />
            {at.recipient} · {formatReviewTime(at.at)}
          </div>
        )}
        {at &&
          view === 'events' &&
          !code &&
          (at.progress ? (
            <ProgressStrip counts={at.progress} />
          ) : (
            <p className="trail-legacy">
              {tr(
                '这次交接只保留了操作，未记录当时的逐行状态。',
                'The handoff was recorded without a line-status snapshot.',
              )}
            </p>
          ))}
        {view === 'events' ? (
          <MaterialTrail
            key={[selectedVersion, handoff, code].join('/')}
            version={selectedVersion}
            handoff={handoff}
            code={code}
            onMaterial={drillMaterial}
            onHandoff={drillHandoff}
            onTransfers={setTransfers}
          />
        ) : (
          <ReviewSnapshot
            key={selectedVersion + handoff}
            version={selectedVersion}
            handoff={handoff}
            onMaterial={drillMaterial}
            onTransfers={setTransfers}
          />
        )}
      </div>
    </Modal>
  )
}

function ReviewSnapshot({
  version,
  handoff,
  onMaterial,
  onTransfers,
}: {
  version: string
  handoff: string
  onMaterial: (code: string) => void
  onTransfers: (items: Handoff[]) => void
}) {
  const [q, setQ] = useState(''),
    [status, setStatus] = useState(''),
    [page, setPage] = useState(1)
  const [data, setData] = useState<Page | null>(null),
    [error, setError] = useState(''),
    [loading, setLoading] = useState(true),
    [retry, setRetry] = useState(0)
  const scroll = useRef<HTMLDivElement>(null)
  const root = '/versions/' + version + '/review-ledger'
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    setLoading(true)
    const params = new URLSearchParams({ handoff, q, status, page: String(page) })
    api<Page>(root + '?' + params, undefined, 'GET', undefined, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) {
          setData(result)
          onTransfers(result.transfers)
          setLoading(false)
          if (scroll.current) scroll.current.scrollTop = 0
        }
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(err.message)
          setLoading(false)
        }
      })
    return () => controller.abort()
  }, [root, handoff, q, status, page, retry, onTransfers])
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1
  return (
    <div className="ledger-snapshot">
      {data?.ambiguous_handoff && !error && !loading && <HandoffTimingNote />}
      {data && !loading && !error && <ProgressStrip counts={data.progress} />}
      {!!data?.reviewers.length && !loading && !error && (
        <details className="reviewer-totals">
          <summary>
            {tr('按复审员统计', 'Totals by reviewer')} · {data.reviewers.length}
          </summary>
          {data.reviewers.map((r) => (
            <p key={r.id}>
              <strong>{r.name || tr('未记录姓名', 'Name not recorded')}</strong> ·{' '}
              {tr(
                `已审 ${r.reviewed} 行，批准 ${r.APPROVED}，例外批准 ${r.EXCEPTION_APPROVED}，不批准 ${r.REJECTED}`,
                `${r.reviewed} reviewed, ${r.APPROVED} approved, ${r.EXCEPTION_APPROVED} exceptions, ${r.REJECTED} rejected`,
              )}
              {r.RETURNED ? tr(`，退回修改 ${r.RETURNED}`, `, ${r.RETURNED} changes requested`) : ''}
            </p>
          ))}
        </details>
      )}
      <div className="record-toolbar">
        <input
          type="search"
          aria-label={tr('搜索物料或复审员', 'Search materials or reviewers')}
          placeholder={tr('搜索物料号、名称或复审员', 'Search material or reviewer')}
          value={q}
          onChange={(e) => {
            setQ(e.target.value)
            setPage(1)
          }}
        />
        <select
          aria-label={tr('复审状态', 'Review status')}
          value={status}
          onChange={(e) => {
            setStatus(e.target.value)
            setPage(1)
          }}
        >
          <option value="">{systemText('全部状态')}</option>
          {Object.keys(decisions)
            .filter((k) => k !== 'BATCH_APPROVED')
            .map((k) => (
              <option key={k} value={k}>
                {decision(k)}
              </option>
            ))}
        </select>
      </div>
      <div className="record-scroll" ref={scroll} aria-busy={loading}>
        {error ? (
          <>
            <Notice message={error} tone="error" />
            <button className="text-button" onClick={() => setRetry(retry + 1)}>
              {tr('重试', 'Retry')}
            </button>
          </>
        ) : loading ? (
          <p className="muted">{systemText('正在读取…')}</p>
        ) : (
          <table className="ledger-table">
            <thead>
              <tr>
                {[
                  tr('物料号 / 名称', 'Material'),
                  tr('复审状态', 'Decision'),
                  tr('复审员', 'Reviewer'),
                  tr('审核时间', 'Reviewed at'),
                  tr('备注', 'Note'),
                ].map((label) => (
                  <th key={label}>{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data?.items.map((r) => (
                <tr key={r.id}>
                  <td>
                    <button type="button" className="text-button" onClick={() => onMaterial(r.code)}>
                      {r.code}
                    </button>
                    <small>{r.name}</small>
                  </td>
                  <td>
                    <span className={'ledger-decision ' + r.status}>{decision(r.status)}</span>
                  </td>
                  <td>{r.reviewer || '—'}</td>
                  <td>{r.at ? formatReviewTime(r.at) : '—'}</td>
                  <td>{r.note || '—'}</td>
                </tr>
              ))}
              {!data?.items.length && (
                <tr>
                  <td colSpan={5}>{tr('没有符合条件的行项目', 'No matching line items')}</td>
                </tr>
              )}
            </tbody>
          </table>
        )}
      </div>
      <div className="record-pager">
        <span>{tr(`共 ${data?.total ?? 0} 行`, `${data?.total ?? 0} rows`)}</span>
        <PageNavigator page={page} pages={pages} disabled={loading} onPage={setPage} />
      </div>
    </div>
  )
}
