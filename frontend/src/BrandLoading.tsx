import {useEffect, useRef, useState} from 'react'
import logoLight from './brand/mono-neutral-light-intro-draw.svg?raw'
import logoDark from './brand/mono-neutral-dark-intro-draw.svg?raw'
import {systemText,tr} from './i18n'
import './brand-loading.css'

const artwork = {light: {__html: logoLight}, dark: {__html: logoDark}}

export default function BrandLoading({theme, onComplete}: {theme: 'light' | 'dark'; onComplete?: () => void}) {
  const logo = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!onComplete || !logo.current) return
    const element = logo.current
    let active = true
    let fallback: number | undefined
    const frame = requestAnimationFrame(() => {
      // The waiting bar loops. Only the logo's own, one-shot animations gate sign-in.
      if (typeof element.getAnimations === 'function') {
        const animations = element.getAnimations({subtree: true})
        void Promise.allSettled(animations.map(animation => animation.finished)).then(() => {
          if (active) onComplete()
        })
      } else {
        const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
        fallback = window.setTimeout(onComplete, reduce ? 0 : 3800)
      }
    })
    return () => {
      active = false
      cancelAnimationFrame(frame)
      window.clearTimeout(fallback)
    }
  }, [theme, onComplete])

  return <main className="brand-loading" role="status">
    <div className="brand-loading__logo" ref={logo} role="img" aria-label="EASPhub" dangerouslySetInnerHTML={artwork[theme]}/>
    <span className="brand-wait-track" aria-hidden="true"/>
    <span>{tr('正在打开计划审核…', 'Opening Plan Review…')}</span>
  </main>
}

export function Busy({text='正在读取…'}:{text?:string}) {
  const visible=useDelayedLoading(true)
  return <div className="busy brand-busy" role="status">
    {visible&&<div className="brand-busy__content">
      <span className="brand-busy__mark" aria-hidden="true"/>
      <span>{systemText(text)}</span>
      <span className="brand-wait-track" aria-hidden="true"/>
    </div>}
  </div>
}

export function useDelayedLoading(pending: boolean) {
  const [visible, setVisible] = useState(false)
  useEffect(() => {
    if (!pending) {
      setVisible(false)
      return
    }
    const timer = window.setTimeout(() => setVisible(true), 200)
    return () => window.clearTimeout(timer)
  }, [pending])
  return pending && visible
}
