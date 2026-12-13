import { useState } from 'react'

const scope = { scopeWarehouse: '', fromDay: '', toDay: '', scopePeriod: '' }
const initial = { ...scope, state: 'all', search: '', chosenPreview: undefined as string | null | undefined }
export type QueueFilters = typeof initial
export function useQueueFilters() {
  const [filters, set] = useState(initial)
  function change(patch: Partial<QueueFilters>) {
    set((current) => ({ ...current, ...patch }))
  }
  function navigate(state = 'all', keepScope = false, sameView = false) {
    set((previous) => ({
      ...initial,
      ...(keepScope ? previous : {}),
      state,
      search: '',
      chosenPreview: sameView ? previous.chosenPreview : undefined,
    }))
  }
  return { filters, change, navigate, clearScope: () => change(scope), clearFilters: () => set(initial) }
}
