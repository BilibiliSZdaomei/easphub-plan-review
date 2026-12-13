import { FormEvent, useState } from 'react'
import { api } from '../api'
import { systemText } from '../i18n'
import PasswordField from '../PasswordField'
import { Modal, Notice, useFormExit } from '../ui'
export default function Password({
  username,
  accountPassword,
  beforeSubmit,
  onClose,
  onDone,
}: {
  username: string
  accountPassword: boolean
  beforeSubmit: () => boolean
  onClose: () => void
  onDone: () => void
}) {
  const [old, setOld] = useState(''),
    [next, setNext] = useState(''),
    [error, setError] = useState(''),
    [saving, setSaving] = useState(false)
  const close = useFormExit(!!(old || next), saving, onClose)
  async function save(e: FormEvent) {
    e.preventDefault()
    if (saving) return
    if (next === username) {
      setError('新密码不能与登录账号相同')
      return
    }
    if (old === next) {
      setError('新密码与当前密码相同')
      return
    }
    if (!beforeSubmit()) return
    setSaving(true)
    setError('')
    try {
      await api('/password', { current_password: old, password: next })
      onDone()
    } catch (e: any) {
      setError(e.message)
    } finally {
      setSaving(false)
    }
  }
  return (
    <Modal title={systemText('修改密码')} closeDisabled={saving} onClose={close}>
      <form className="modal-body" data-usage-private onSubmit={save} inert={saving || undefined}>
        {error && <Notice message={systemText(error)} tone="error" />}
        {accountPassword && (
          <Notice tone="warn" message={systemText('当前密码与账号相同，建议换成专用密码。')} />
        )}
        <label>
          {systemText('登录账号')}
          <input type="text" readOnly name="username" autoComplete="username" value={username} />
        </label>
        <label>
          {systemText('当前密码')}
          <input
            type="password"
            name="current-password"
            autoComplete="current-password"
            value={old}
            onChange={(e) => setOld(e.target.value)}
            required
          />
        </label>
        <PasswordField
          label={systemText('新密码')}
          required
          value={next}
          onChange={setNext}
          hint={systemText('6–200 位，保存后请用新密码重新登录。')}
        />
        <div className="modal-actions">
          <button type="button" className="secondary" disabled={saving} onClick={close}>
            {systemText('取消')}
          </button>
          <button className="primary" disabled={saving}>
            {systemText('保存新密码')}
          </button>
        </div>
      </form>
    </Modal>
  )
}
