import { useState, useEffect } from 'react'
import type { InboxItem, InboxPage } from './inboxTypes'
import { api, date } from './api'
import { Modal } from './ui'
import PageNavigator from './PageNavigator'
import { tr } from './i18n'
import './notice-thread.css'
export default function NoticeThread({
  note,
  label,
  describe,
  onOpen,
}: {
  note: InboxItem
  label: (n: InboxItem) => string
  describe: (n: InboxItem) => React.ReactNode
  onOpen: (n: InboxItem) => void
}) {
  const [open, setOpen] = useState(false),
    [page, setPage] = useState(1)
  const [result, setResult] = useState<InboxPage>(),
    [error, setError] = useState('')
  useEffect(() => {
    if (!open) return
    const ctrl = new AbortController()
    setError('')
    setResult(undefined)
    api<InboxPage>(
      '/notification-inbox?size=8&page=' + page + '&batch_id=' + encodeURIComponent(note.batch_id),
      undefined,
      'GET',
      undefined,
      ctrl.signal,
    )
      .then((data) => {
        if (!ctrl.signal.aborted) setResult(data)
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(e.message)
      })
    return () => ctrl.abort()
  }, [open, page, note.batch_id])
  const title = tr('本单通知', 'Plan thread')
  return (
    <>
      <button
        type="button"
        className="text-button"
        onClick={() => {
          setResult(undefined)
          setPage(1)
          setOpen(true)
        }}
      >
        {title}
      </button>
      {open && (
        <Modal title={title} onClose={() => setOpen(false)}>
          <div className="modal-body notice-thread">
            <strong>{note.title}</strong>
            <small>
              {note.number} ·{' '}
              {tr(
                '仅显示发给我的通知，查看列表不标为已读',
                'Your notifications only. Viewing this list leaves them unread.',
              )}
            </small>
            {result ? (
              <>
                <ol>
                  {result.items.map((item) => (
                    <li key={item.id} data-seen={item.seen}>
                      <div>
                        <b>{label(item)}</b> <small>{date(item.at)}</small>
                      </div>
                      <p>{describe(item)}</p>
                      <button
                        className="text-button"
                        onClick={() => {
                          setOpen(false)
                          onOpen(item)
                        }}
                      >
                        {item.action ? tr('前往办理', 'Go to task') : tr('打开计划', 'Open plan')}
                      </button>
                    </li>
                  ))}
                </ol>
                {!result.items.length && <small>{tr('暂无记录', 'No notifications')}</small>}
                {result.total > result.size && (
                  <PageNavigator
                    disabled={false}
                    page={result.page}
                    pages={Math.ceil(result.total / result.size)}
                    onPage={setPage}
                  />
                )}
              </>
            ) : (
              <span role="status">{error || tr('读取中…', 'Loading…')}</span>
            )}
          </div>
        </Modal>
      )}
    </>
  )
}
