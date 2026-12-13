import type { Options } from 'canvas-confetti'
import { allowMotion, reduceMotion } from './motion'

export type ApprovalSide = 'reviewer' | 'planner'

export function playApprovalConfetti(side: ApprovalSide) {
  if (!allowMotion()) return
  const canvas = document.createElement('canvas')
  canvas.className = 'approval-confetti'
  canvas.setAttribute('aria-hidden', 'true')
  let disposed = false
  let reset: (() => void) | undefined
  function stop() {
    if (disposed) return
    disposed = true
    document.removeEventListener('visibilitychange', stop)
    reduceMotion.removeEventListener('change', stop)
    reset?.()
    canvas.remove()
  }

  async function launch() {
    const { default: confetti } = await import('canvas-confetti')
    if (disposed || !allowMotion()) return
    document.body.appendChild(canvas)
    const fire = confetti.create(canvas, { resize: true, disableForReducedMotion: true })
    reset = fire.reset
    const small = canvas.clientWidth < 760
    const speed = Math.max(34, Math.min(84, canvas.clientHeight * (small ? 0.052 : 0.072)))
    const palette =
      side === 'reviewer'
        ? ['#286BEB', '#58BDFF', '#11BBA5', '#FFBD37', '#FF7958', '#865CF6']
        : ['#FFB623', '#FF7459', '#FF5687', '#4A87FF', '#17CDB5', '#9666FF']
    const common: Options = {
      colors: palette,
      decay: 0.923,
      gravity: 1.24,
      ticks: 138,
      scalar: small ? 0.76 : 0.98,
      shapes: ['square', 'circle', 'square'],
    }
    // Two fans rise from the edges. A few slower gold stars fall between the ribbons.
    const bursts = [1, -1].flatMap((direction) => {
      const angle = 90 - direction * (small ? 17 : 34)
      const origin = { x: direction === 1 ? 0.035 : 0.965, y: 0.75 }
      return [
        fire({
          ...common,
          origin,
          angle,
          particleCount: small ? 46 : 92,
          spread: small ? 42 : 65,
          startVelocity: speed,
        }),
        fire({
          ...common,
          origin,
          angle,
          particleCount: small ? 6 : 13,
          spread: 42,
          startVelocity: speed * 0.84,
          shapes: ['star'],
          colors: ['#FFB819', '#FFDB68'],
          gravity: 0.94,
          ticks: 150,
        }),
      ]
    })
    await Promise.all(bursts)
  }

  document.addEventListener('visibilitychange', stop)
  reduceMotion.addEventListener('change', stop)
  // Decorative assets must never delay or change a successful workflow response.
  void launch().then(stop, stop)
  return stop
}
