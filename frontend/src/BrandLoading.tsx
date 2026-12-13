import {useEffect, useRef, useState} from 'react'
import logoLight from './brand/mono-neutral-light-intro-draw.svg?raw'
import logoDark from './brand/mono-neutral-dark-intro-draw.svg?raw'
import {systemText,tr} from './i18n'
import {reduceMotion} from './motion'
import './brand-loading.css'

const artwork = {light: {__html: logoLight}, dark: {__html: logoDark}}

export default function BrandLoading({theme}: {theme: 'light' | 'dark'}) {
  const logo = useRef<HTMLDivElement>(null)
  useEffect(()=>{
    // The workspace opens as soon as its data is ready, even if the drawing is still in progress.
    if(!reduceMotion.matches){
      logo.current?.getAnimations?.({subtree:true}).forEach(animation=>animation.updatePlaybackRate(3))
    }
  },[theme])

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

// One moving highlight for the entire preview, regardless of the number of materials.
export function PlanLoading() {
  return <div className="plan-loading" role="status">
    <span className="plan-loading__label">
      <span className="brand-busy__mark" aria-hidden="true"/>
      {tr('正在读取计划…', 'Loading plan…')}
    </span>
    <div className="plan-loading__heading" aria-hidden="true"><i/><i/></div>
    <div className="plan-loading__grid" aria-hidden="true">
      <div><i/><i/><i/></div>
      {[66, 84, 58, 74, 62, 90].map(width => (
        <div key={width}><i/><i style={{width:width+'%'}}/><i/><i/><i/></div>
      ))}
    </div>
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
