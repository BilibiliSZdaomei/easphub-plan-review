import { useState } from 'react'

const scope = { scopeOwner: '', scopeWarehouse: '', fromDay: '', toDay: '', scopePeriod: '' }
const initial = { ...scope, page: 1, category: 'all', state: 'all', search: '', chosenPreview: undefined as string | null | undefined }
export type QueueFilters = typeof initial
export function useQueueFilters() {
  const [filters, set] = useState(initial)
  function change(patch: Partial<QueueFilters>) {
    set((current) => ({
      ...current,
      ...('chosenPreview' in patch ? {} : { page: 1, chosenPreview: current.chosenPreview === null ? null : undefined }),
      ...patch,
    }))
  }
  function navigate(state = 'all', keepScope = false, sameView = false) {
    set((previous) => ({
      ...initial,
      ...(keepScope ? previous : {}),
      state,
      category: 'all',
      page: 1,
      search: '',
      chosenPreview: sameView ? previous.chosenPreview : undefined,
    }))
  }
  return { filters, change, navigate, clearScope: () => change(scope), clearFilters: () => set(initial) }
}
