import { ArrowRight, ChevronDown, Eye, EyeOff, Info, LockKeyhole, UserRound } from 'lucide-react'
import { FormEvent, useEffect, useRef, useState } from 'react'
import { api, setCsrf } from '../api'
import wordmarkDark from '../brand/mono-neutral-dark.svg'
import wordmarkLight from '../brand/mono-neutral-light.svg'
import { systemText, tr } from '../i18n'
import { Notice } from '../ui'
import DisplayControls from './DisplayControls'
import { SignInScene } from './SignInScene'

export function Login({
  onLogin,
  eaTheme,
  onThemeChange,
  passwordChangedFor,
  busy,
  onBusy,
}: {
  passwordChangedFor: string
  onLogin: (u: any, accountPassword: boolean) => void
  eaTheme: 'light' | 'dark'
  onThemeChange: (next: 'light' | 'dark') => void
  busy: boolean
  onBusy: (value: boolean) => void
}) {
  const [showPassword, setShowPassword] = useState(false),
    [error, setError] = useState('')
  const [capsLock, setCapsLock] = useState(false)
  const passwordInput = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (error && !busy) passwordInput.current?.focus()
  }, [error, busy])
  async function enter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const values = new FormData(event.currentTarget)
    const username = String(values.get('username') || '').trim()
    const password = String(values.get('password') || '')
    if (!username || !password) return
    onBusy(true)
    setError('')
    try {
      const result = await api('/sessions', { username, password })
      setCsrf(result.csrf)
      onLogin(result.user, password === result.user.username)
    } catch (e: any) {
      setError(e.message)
      onBusy(false)
    }
  }
  return (
    <div className="sign-in">
      <header className="sign-in__header">
        <img
          className="sign-in__wordmark"
          src={eaTheme === 'dark' ? wordmarkDark : wordmarkLight}
          alt="EASPhub"
          width="856"
          height="196"
        />
        <div className="sign-in__tools">
          <DisplayControls theme={eaTheme} onThemeChange={onThemeChange} />
        </div>
      </header>
      <main className="sign-in__main">
        <div className="sign-in__panel">
          <div className="sign-in__cover">
            <SignInScene />
            <div className="sign-in__identity">
              <h1>{systemText('计划审核')}</h1>
              <p>{tr('欧洲备件数据及业务应用平台', 'Europe After-Sales Parts Hub')}</p>
            </div>
          </div>
          <section className="sign-in__workspace" aria-labelledby="sign-in-heading">
            <form
              className="sign-in__form"
              onSubmit={enter}
              onInput={() => error && setError('')}
              aria-busy={busy}
            >
              <h2 id="sign-in-heading">{systemText('账号登录')}</h2>
              {passwordChangedFor && (
                <Notice tone="success" message={systemText('密码已更新，请用新密码登录。')} />
              )}
              <div className="sign-in__field">
                <label htmlFor="sign-in-account">{systemText('账号')}</label>
                <div className="sign-in__input">
                  <UserRound aria-hidden="true" size={18} />
                  <input
                    id="sign-in-account"
                    name="username"
                    autoComplete="username"
                    autoCapitalize="none"
                    spellCheck={false}
                    required
                    defaultValue={passwordChangedFor}
                    pattern=".*\S.*"
                    placeholder={tr('请输入账号', 'Enter your username')}
                  />
                </div>
              </div>
              <div className="sign-in__field">
                <label htmlFor="sign-in-password">
                  {systemText('密码')}
                  {capsLock && (
                    <span className="caps-hint" role="status">
                      {tr('大写锁定已开启', 'Caps Lock is on')}
                    </span>
                  )}
                </label>
                <div className="sign-in__input">
                  <LockKeyhole aria-hidden="true" size={18} />
                  <input
                    ref={passwordInput}
                    id="sign-in-password"
                    aria-describedby={error ? 'sign-in-feedback' : undefined}
                    name="password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="current-password"
                    autoCapitalize="none"
                    spellCheck={false}
                    onKeyUp={(e) => setCapsLock(e.getModifierState('CapsLock'))}
                    onBlur={() => setCapsLock(false)}
                    required
                    placeholder={tr('请输入密码', 'Enter your password')}
                  />
                  <button
                    type="button"
                    className="sign-in__reveal"
                    aria-label={
                      showPassword ? tr('隐藏密码', 'Hide password') : tr('显示密码', 'Show password')
                    }
                    aria-pressed={showPassword}
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => setShowPassword(!showPassword)}
                  >
                    {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                  </button>
                </div>
              </div>
              <div className="sign-in__feedback" id="sign-in-feedback">
                {error && <Notice message={systemText(error)} tone="error" />}
              </div>
              <button type="submit" className="primary sign-in__submit" disabled={busy} aria-busy={busy}>
                {busy ? tr('正在登录…', 'Signing in…') : tr('登录', 'Sign in')}
                {!busy && <ArrowRight size={18} aria-hidden="true" />}
              </button>
              <details className="usage-disclosure">
                <summary>
                  <Info size={15} aria-hidden="true" />
                  {tr('使用统计说明', 'About usage statistics')}
                  <ChevronDown size={14} aria-hidden="true" />
                </summary>
                <p>
                  {tr(
                    '管理员可查看授权市场的提交、审核和放行记录。详情保存时记录前台用时和加载时长。为改进体验，系统还汇总访问、复审操作次数、横向滚动距离、有效用时和保存结果，保留 30 天。体验统计不保存搜索词、键盘输入或屏幕录像。',
                    'Administrators can view submissions, reviews and releases in their markets. Detail saves include active and load times. To improve the product, we retain visit counts and review summaries for 30 days, including actions, horizontal scroll distance, active time and save results. These metrics exclude search terms, typed content and screen recordings.',
                  )}
                </p>
              </details>
            </form>
          </section>
        </div>
      </main>
    </div>
  )
}
