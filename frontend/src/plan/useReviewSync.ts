import type { RefObject } from 'react'
import { useEffectEvent } from 'react'
import { api } from '../api'
import { syncTarget, type ReviewCursor, type ReviewHead } from './workflow'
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
  const follow = useEffectEvent(async (head: ReviewHead, source: ReviewCursor, query: string, signal: AbortSignal) => {
    if (!enabled || !ver || lock.current || query !== queryIdentity || source.id !== ver.id ||
        source.revision !== ver.revision || source.batch_title !== ver.batch_title) return
    const target = syncTarget(ver, head)
    if (target) await reload(target, signal)
  })
  useVisibleCheck(ver?.id ?? '', async signal => {
    if (!ver || lock.current) return
    let head
    try {
      head = await api<ReviewHead>(
        '/versions/' + ver.id + '/review-head', undefined, 'GET', undefined, signal,
      )
    } catch (error) {
      if (!signal.aborted && accessLost(error)) onLost()
      return
    }
    if (!signal.aborted) await follow(head, ver, queryIdentity, signal)
  })
}
