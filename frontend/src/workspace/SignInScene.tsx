import { Pause, Play } from 'lucide-react'
import { memo, useState } from 'react'
import mark from '../brand/facet-blue-light.svg'
import { tr, useLanguage } from '../i18n'
import './sign-in-scene.css'

// One belt step matches the spacing between parcels. The two end frames are identical.
const artwork = (
  <svg className="parcel-scene" viewBox="0 0 540 400" aria-hidden="true" focusable="false">
    <defs>
      <linearGradient id="parcel-top" x2=".8" y2="1">
        <stop stopColor="#d4e9ff" />
        <stop offset=".64" stopColor="#fff" />
        <stop offset="1" stopColor="#e8f1ff" />
      </linearGradient>
      <linearGradient id="parcel-left" x2=".85" y2=".6">
        <stop stopColor="#fff" />
        <stop offset="1" stopColor="#c1d9ff" />
      </linearGradient>
      <linearGradient id="parcel-right" x1="1" x2="0" y2="1">
        <stop stopColor="#acd5ff" />
        <stop offset="1" stopColor="#689af2" />
      </linearGradient>
      <linearGradient id="parcel-tape" x2=".9" y2=".6">
        <stop stopColor="#83d6ff" />
        <stop offset=".54" stopColor="#4085ff" />
        <stop offset="1" stopColor="#2163f7" />
      </linearGradient>
      <linearGradient id="parcel-rail" x2="0" y2="1">
        <stop stopColor="#4485ef" />
        <stop offset=".25" stopColor="#245dd1" />
        <stop offset="1" stopColor="#133986" />
      </linearGradient>
      <linearGradient id="parcel-roller">
        <stop stopColor="#5187e7" />
        <stop offset=".25" stopColor="#98c7ff" />
        <stop offset=".54" stopColor="#72a9ff" />
        <stop offset="1" stopColor="#3870d3" />
      </linearGradient>
      <pattern id="parcel-belt" patternUnits="userSpaceOnUse" width="20" height="160" y="-80">
        <rect x="1" width="18" height="160" fill="url(#parcel-roller)" />
      </pattern>
      <pattern id="parcel-lights" patternUnits="userSpaceOnUse" width="100" height="26">
        <rect x="10" y="6" width="56" height="4" rx="2" fill="#11387f" />
        <rect x="10" y="6" width="22" height="3" rx="1.5" fill="#8cf9ff" />
        <circle cx="83" cy="10" r="3" fill="#76abff" stroke="#184588" />
        <path d="M98 0v26" stroke="#153f93" />
      </pattern>
      <linearGradient id="parcel-scan" x2="0" y2="1">
        <stop stopColor="#62fff8" stopOpacity="0" />
        <stop offset="1" stopColor="#2debd5" stopOpacity=".76" />
      </linearGradient>
      <linearGradient id="parcel-seal" x2=".6" y2="1">
        <stop stopColor="#75fff1" />
        <stop offset="1" stopColor="#2de2d1" />
      </linearGradient>
      <radialGradient id="parcel-shadow">
        <stop stopColor="#051853" stopOpacity=".92" />
        <stop offset="1" stopColor="#123172" stopOpacity="0" />
      </radialGradient>
      <g id="parcel">
        <ellipse cy="7" rx="146" ry="73" fill="url(#parcel-shadow)" />
        <path d="M-110 2 0 59 114 2 0-55Z" fill="#10337a" opacity=".6" />
        <path d="M-108 0v-112L0-166l108 54V0L0 54Z" fill="url(#parcel-top)" />
        <g transform="matrix(1 .5 0 1 -108 -112)">
          <rect width="108" height="112" fill="url(#parcel-left)" />
          <image href={mark} x="6" y="18" width="52" height="52" />
          <path d="M17 85h35m-35 6h20" stroke="#769ede" strokeWidth="2.5" />
          <path
            d="M79 78v13m10-13v13m-14-9 4-5 4 5m2 0 4-5 4 5m-18 13h18"
            fill="none"
            stroke="#4271c0"
            strokeWidth="2"
          />
        </g>
        <g transform="matrix(1 -.5 0 1 0 -58)">
          <rect width="108" height="112" fill="url(#parcel-right)" />
          <path d="M42 0h24v36l-4-2-4 2-4-2-4 2-4-2-4 2Z" fill="#2053c5" />
          <rect x="20" y="52" width="68" height="42" rx="3" fill="#eff8ff" />
          <path d="M26 60h24m4 0h9" stroke="#5886c8" strokeWidth="2.5" />
          <path
            d="M26 68h2v18h-2zm4 0h1v18h-1zm4 0h4v18h-4zm6 0h2v18h-2zm4 0h1v18h-1zm3 0h3v18h-3zm6 0h1v18h-1zm3 0h4v18h-4zm6 0h2v18h-2zm4 0h1v18h-1zm3 0h3v18h-3zm6 0h1v18h-1zm3 0h4v18h-4z"
            fill="#214681"
          />
        </g>
        <path d="M-66-133 42-79l24-12-108-54Z" fill="url(#parcel-tape)" />
        <path
          d="m-108-112 108 54 108-54M0-58V54"
          fill="none"
          stroke="white"
          strokeOpacity=".65"
          strokeWidth="1.5"
        />
        <path d="m-54-139 108 54v32" fill="none" stroke="#2159bf" strokeOpacity=".44" />
      </g>
    </defs>

    <g transform="translate(270 225)">
      <path d="M-400 108 400-292v222L-400 330Z" fill="#103774" opacity=".35" />
      <g transform="matrix(1 -.5 1 .5 0 0)">
        <rect x="-400" y="-91" width="800" height="182" fill="#133b94" />
        <path d="M-400-88h800" stroke="#b2e8ff" strokeWidth="6" />
        <path d="M-400-83h800" stroke="#4288ed" strokeWidth="5" />
      </g>
      <g className="parcel-train">
        <rect
          transform="matrix(1 -.5 1 .5 0 0)"
          x="-400"
          y="-78"
          width="1200"
          height="156"
          fill="url(#parcel-belt)"
        />
        <use href="#parcel" />
        <use href="#parcel" x="400" y="-200" />
      </g>
      <g transform="matrix(1 -.5 0 1 0 90)">
        <rect x="-300" width="600" height="34" fill="#0f3481" />
        <rect x="-300" width="600" height="26" fill="url(#parcel-rail)" />
        <rect x="-300" width="600" height="26" fill="url(#parcel-lights)" />
        <path d="M-300-5h600" stroke="#73b8ff" strokeWidth="10" />
        <path d="M-300-1h600" stroke="#c4edff" strokeWidth="2" />
      </g>

      <g className="parcel-reader">
        <path
          d="M-125-88v-28l30-15m190 0 30 15v28M-125-20V5l30 15m190 0 30-15v-25"
          fill="none"
          stroke="#aefaff"
          strokeWidth="2.5"
          strokeLinecap="round"
        />
        <g className="parcel-beam">
          <path d="M-108 0V-54L0 0v54Z" fill="url(#parcel-scan)" />
          <path d="M108 0V-54L0 0v54Z" fill="url(#parcel-scan)" />
          <path d="M-117-4 0 55 117-4" fill="none" stroke="#38ffe5" strokeWidth="8" opacity=".5" />
          <path d="M-117-4 0 55 117-4" fill="none" stroke="#f1ffff" strokeWidth="2" />
        </g>
      </g>
      <g transform="translate(102 -115)">
        <g className="parcel-seal">
          <circle r="39" fill="#4fffe9" fillOpacity=".2" stroke="#bafffa" strokeOpacity=".58" />
          <circle r="30" fill="url(#parcel-seal)" stroke="#c1fff8" strokeWidth="2" />
          <path
            d="m-12 1 8 8 17-18"
            fill="none"
            stroke="#064d70"
            strokeWidth="5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </g>
      </g>
    </g>
  </svg>
)

export const SignInScene = memo(function SignInScene() {
  useLanguage()
  const [paused, setPaused] = useState(false)
  const label = paused ? tr('播放动画', 'Play animation') : tr('暂停动画', 'Pause animation')
  return (
    <div className="sign-in-scene" data-paused={paused}>
      {artwork}
      <button
        type="button"
        className="sign-in-scene__toggle"
        aria-label={label}
        title={label}
        onClick={() => setPaused(!paused)}
      >
        {paused ? <Play size={15} aria-hidden="true" /> : <Pause size={15} aria-hidden="true" />}
      </button>
    </div>
  )
})
