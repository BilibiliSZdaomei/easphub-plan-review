import type { RefObject } from 'react'
import { useEffectEvent } from 'react'
import { api } from '../api'
import { syncTarget, type ReviewCursor } from './workflow'
import { useVisibleCheck } from './usePlanVisibility'
import { accessLost } from './visibility'

export function useReviewSync(
  ver: ReviewCursor | null,
  enabled: boolean,
  lock: RefObject<boolean>,
  queryIdentity: string,
  reload: (id: string, signal: AbortSignal) => Promise<void>,
  onLost: () => void,
) {
  // A drawer, historical round or unsaved edit pauses automatic reloads only.
  // Read the latest state again after the network round trip.
  const follow = useEffectEvent(async (head: { revision: number; current_id: string }, query: string, signal: AbortSignal) => {
    if (!enabled || !ver || lock.current || query !== queryIdentity) return
    const target = syncTarget(ver, head)
    if (target) await reload(target, signal)
  })
  useVisibleCheck(ver?.id ?? '', async signal => {
    if (!ver || lock.current) return
    let head
    try {
      head = await api<{ revision: number; current_id: string }>(
        '/versions/' + ver.id + '/review-head', undefined, 'GET', undefined, signal,
      )
    } catch (error) {
      if (!signal.aborted && accessLost(error)) onLost()
      return
    }
    if (!signal.aborted) await follow(head, queryIdentity, signal)
  })
}
