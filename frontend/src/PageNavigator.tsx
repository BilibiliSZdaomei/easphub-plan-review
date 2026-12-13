import { Check, ChevronLeft, ChevronRight } from 'lucide-react'
import { useState } from 'react'
import { systemText, tr } from './i18n'
import './page-navigator.css'

type Props = {
  page: number
  pages: number
  disabled: boolean
  onPage: (next: number) => void
  previousLabel?: string
  nextLabel?: string
}

export default function PageNavigator({
  page,
  pages,
  disabled,
  onPage,
  previousLabel = systemText('上一页'),
  nextLabel = systemText('下一页'),
}: Props) {
  return (
    <span className="page-navigator" role="group" aria-label={tr('翻页', 'Pagination')}>
      <button
        type="button"
        disabled={disabled || page <= 1}
        aria-label={previousLabel}
        title={previousLabel}
        onClick={() => onPage(page - 1)}
      >
        <ChevronLeft size={16} />
      </button>
      {pages > 1 ? (
        <PageNumber key={page + '/' + pages} page={page} pages={pages} disabled={disabled} onPage={onPage} />
      ) : (
        <span className="page-single">1 / 1</span>
      )}
      <button
        type="button"
        disabled={disabled || page >= pages}
        aria-label={nextLabel}
        title={nextLabel}
        onClick={() => onPage(page + 1)}
      >
        <ChevronRight size={16} />
      </button>
    </span>
  )
}

function PageNumber({ page, pages, disabled, onPage }: Props) {
  const [draft, setDraft] = useState<string | null>(null)
  const target = Number(draft)
  const changed = draft !== null && draft !== String(page)
  const valid = target >= 1 && target <= pages && Number.isInteger(target)
  const label = tr('跳转到页码', 'Go to page')
  const limit = tr('请输入 1 至 ' + pages + ' 的页码', 'Enter a page from 1 to ' + pages)
  function go() {
    if (disabled || !valid) return
    setDraft(null)
    if (target !== page) onPage(target)
  }
  return (
    <span
      className="page-number"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setDraft(null)
      }}
      onKeyDown={(event) => {
        if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return
        if (event.key === 'Escape') {
          event.stopPropagation()
          event.preventDefault()
          setDraft(null)
          event.currentTarget.querySelector('input')?.focus({ preventScroll: true })
        }
      }}
    >
      <input
        type="text"
        inputMode="numeric"
        autoComplete="off"
        disabled={disabled}
        style={{ width: Math.max(3, String(pages).length + 1.5) + 'em' }}
        value={draft ?? String(page)}
        aria-label={label}
        aria-invalid={(changed && !valid) || undefined}
        aria-description={limit}
        title={changed && !valid ? limit : label}
        onFocus={(event) => event.target.select()}
        onClick={(event) => {
          if (draft === null) event.currentTarget.select()
        }}
        onChange={(event) => {
          if (/^\d*$/.test(event.target.value)) setDraft(event.target.value)
        }}
        onKeyDown={(event) => {
          if (event.key !== 'Enter' || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229)
            return
          event.preventDefault()
          event.stopPropagation()
          go()
        }}
      />
      <span className="page-total" style={{ minWidth: Math.max(2.4, String(pages).length + 1.4) + 'em' }}>
        {changed && valid && target !== page ? (
          <button
            type="button"
            className="page-go"
            aria-label={tr('跳转到第 ' + target + ' 页', 'Go to page ' + target)}
            disabled={disabled}
            onMouseDown={(event) => event.preventDefault()}
            onClick={go}
          >
            <Check size={16} />
          </button>
        ) : (
          <span aria-live="polite">{changed && !valid ? '1–' + pages : '/ ' + pages}</span>
        )}
      </span>
    </span>
  )
}
