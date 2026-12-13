import { api } from '../api'
import { tr } from '../i18n'
import { TableState } from '../ReviewTable'

export type Edit = { id: string; values: Record<string, unknown>; reference?: unknown }
export type RowReview = { revision: number; ids: string[]; [key: string]: unknown }
export type SaveReceipt = {
  revision: number
  summary: { total: number }
  count: number
  exception_count: number
  preserved: number
  skipped?: { reason: string }[]
}
type Options = { q: string; filter: string; page: number; pageSize: number; tableState: TableState }
export function planQuery({ q, filter, page, pageSize, tableState }: Options) {
  const filterContext = '?q=' + encodeURIComponent(q) + '&filter=' + encodeURIComponent(filter)
  const tableQuery =
    filterContext +
    '&sort_key=' +
    encodeURIComponent(tableState.sortKey) +
    '&sort_direction=' +
    tableState.sortDirection
  const versionQuery = tableQuery + '&page=' + page + '&page_size=' + pageSize + '&window_size=64'
  const filterKey = JSON.stringify(tableState.filters)
  const queryIdentity = versionQuery + filterKey
  function currentTable() {
    return {
      q,
      filter,
      page,
      page_size: pageSize,
      column_filters: tableState.filters,
      sort_key: tableState.sortKey,
      sort_direction: tableState.sortDirection,
    }
  }

  return { filterContext, tableQuery, versionQuery, filterKey, queryIdentity, table: currentTable() }
}

export function planWriter(
  ver: { id: string; revision: number },
  table: ReturnType<typeof planQuery>['table'],
) {
  function checkReceipt(result: SaveReceipt, previous: number, review = false) {
    if (
      !Number.isSafeInteger(result?.revision) ||
      result.revision < previous ||
      !Number.isSafeInteger(result.summary?.total) ||
      (review && !Number.isSafeInteger(result.count))
    ) {
      throw new Error(
        tr('未收到完整的保存结果，请核对后重试。', 'Save not confirmed. Check the result before retrying.'),
      )
    }
  }
  async function saveItems(changes: Edit[]) {
    const result = await api<SaveReceipt>(
      '/versions/' + ver.id + '/items',
      { revision: ver.revision, changes, table_view: table },
      'PATCH',
    )
    checkReceipt(result, ver.revision)
    return { ...result, priorRevision: ver.revision, affectedIds: new Set(changes.map((c) => c.id)) }
  }
  async function saveReviews(data: RowReview) {
    const result = await api<SaveReceipt>('/versions/' + ver.id + '/reviews', { ...data, table_view: table })
    checkReceipt(result, data.revision, true)
    return { ...result, priorRevision: data.revision, affectedIds: new Set(data.ids) }
  }

  return { saveItems, saveReviews }
}
