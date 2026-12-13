import { useEffect } from 'react'
import type { Notify } from '../ActionFeedback'
import { APP_BASE } from '../api'
import { tr } from '../i18n'
import { remember, saved } from '../preferences'
import { newApprovals, type ApprovalResult } from './approval'

// Share the receipt between the queue and deep links. A tab still remembers if storage is unavailable.
const tabReceipts = new Map<string, Set<string>>()

export function usePlannerApproval(
  userId: string,
  results: ApprovalResult | readonly ApprovalResult[] | null,
  notify: Notify,
) {
  useEffect(() => {
    if (!results) return
    const plans = 'current_id' in results ? [results] : results
    if (!plans.some((p) => p.owner === userId && p.state === 'APPROVED')) return

    const show = () => {
      if (document.hidden) return
      const key = 'plan-review.approvals:' + APP_BASE + ':' + userId
      const seen = tabReceipts.get(key) ?? new Set<string>()
      for (const id of saved(key)?.split(',') ?? []) seen.add(id)
      const fresh = newApprovals(plans, userId, seen)
      if (!fresh.length) return
      tabReceipts.set(key, seen)
      remember(key, [...seen].join(','))
      const label =
        fresh.length === 1
          ? tr('你的计划已整单通过', 'Your plan was approved in full')
          : tr(fresh.length + ' 份计划已整单通过', fresh.length + ' plans approved in full')
      notify(label, 'success', {
        side: 'planner',
        planTitle: fresh.length === 1 ? fresh[0].title : undefined,
      })
    }
    if (!document.hidden) return show()
    document.addEventListener('visibilitychange', show, { once: true })
    return () => document.removeEventListener('visibilitychange', show)
  }, [userId, results, notify])
}
