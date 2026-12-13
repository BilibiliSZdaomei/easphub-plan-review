import { useEffect, useState, type ComponentType } from 'react'
import { Busy } from '../BrandLoading'

// Start page data effects as soon as the code arrives. A Suspense fallback
// followed by a second data placeholder can otherwise stall the first request.
export function loadPage<P extends object>(
  load: () => Promise<{ default: ComponentType<P> }>,
  Loading: ComponentType = Busy,
) {
  let ready: ComponentType<P> | undefined
  let pending: Promise<ComponentType<P>> | undefined
  function prepare() {
    return (pending ??= load().then(
      (module) => (ready = module.default),
      (error) => {
        pending = undefined
        throw error
      },
    ))
  }
  function Page(props: P) {
    const [Screen, setScreen] = useState(() => ready)
    useEffect(() => {
      if (Screen) return
      let active = true
      prepare().then(
        (component) => {
          if (active) setScreen(() => component)
        },
        (error) => {
          if (active)
            setScreen(() => {
              throw error
            })
        },
      )
      return () => {
        active = false
      }
    }, [Screen])
    return Screen ? <Screen {...props} /> : <Loading />
  }
  Page.preload = () => {
    void prepare().catch(() => {})
  }
  return Page
}
