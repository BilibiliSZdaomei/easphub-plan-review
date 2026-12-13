import { useRef, useState } from 'react'
import { Download, Upload } from 'lucide-react'
import { api, BASE } from './api'
import { getLanguage, tr as t } from './i18n'
import { num } from './insightFields'

export default function ReleaseFollowUp({
  path,
  available,
  refresh,
}: {
  path: string
  available: boolean
  refresh: () => Promise<unknown>
}) {
  const [replace, setReplace] = useState(false),
    [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(''),
    [error, setError] = useState('')
  const input = useRef<HTMLInputElement>(null)
  async function upload(file: File) {
    setBusy(true)
    setError('')
    setMessage('')
    const form = new FormData()
    form.append('file', file)
    form.append('replace', String(replace))
    try {
      const result = await api<{ changed: number; total: number }>('/work-records/observations/file', form)
      setMessage(
        t('导入完成，更新 ', 'Import complete. Updated ') +
          num(result.changed) +
          ' / ' +
          num(result.total) +
          t(' 行', ' lines'),
      )
      setReplace(false)
      await refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="wi-panel">
      <header>
        <h3>{t('回填销量、库存与满足量', 'Record sales, stock and filled demand')}</h3>
      </header>
      <div className="wi-upload">
        <a href={BASE + path + '&template=' + (getLanguage() === 'en' ? 'en' : 'zh')} download>
          <Download size={15} />
          {available ? t('下载已放行明细', 'Download releases') : t('下载空白模板', 'Blank template')}
        </a>
        <input
          type="file"
          ref={input}
          accept=".xlsx"
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file) void upload(file)
          }}
        />
        <button className="secondary" disabled={busy} onClick={() => input.current?.click()}>
          <Upload size={15} />
          {busy ? t('导入中…', 'Importing…') : t('导入跟踪结果', 'Import results')}
        </button>
        <label>
          <input
            type="checkbox"
            checked={replace}
            disabled={busy}
            onChange={(e) => setReplace(e.target.checked)}
          />
          {t('覆盖同一放行行的已有记录', 'Replace existing observations')}
        </label>
      </div>
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
      <p className="wi-note">
        {t(
          '填写绿色表头下的六列，每次最多 5,000 条。观察从放行次日或之后开始，同仓同物料的观察期不可重叠。',
          'Fill the six green columns, up to 5,000 records at a time. Start after release. No overlapping periods for the same warehouse and material.',
        )}
      </p>
    </section>
  )
}
