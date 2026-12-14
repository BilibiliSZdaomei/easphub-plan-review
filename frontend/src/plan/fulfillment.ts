export type WindowDays = 30 | 90
export type Period = { start: string; met: number; missed: number; unknown: number }
export type Evidence = {
  snapshot: string
  cutoff: string
  preview: boolean
  country: string
  sku: string
  scope: 'stock' | 'combined'
  periods: Record<WindowDays, Period>
  offset: number
  misses: { id: string; day: string; order: string }[]
  export_url?: string
}

export function figures(data: Evidence, days: WindowDays) {
  const info = data.periods[days]
  const total = info.met + info.missed + info.unknown
  const percent = total && !info.unknown ? ((100 * info.met) / total).toFixed(1) + '%' : null
  const orders = data.misses.filter((miss) => miss.day >= info.start)
  return { ...info, total, percent, orders, more: orders.length < info.missed }
}

export function appendPage(previous: Evidence, page: Evidence) {
  if (
    page.snapshot !== previous.snapshot ||
    page.country !== previous.country ||
    page.sku !== previous.sku ||
    page.offset !== previous.misses.length ||
    page.cutoff !== previous.cutoff ||
    !page.misses.length
  )
    throw Error('Unexpected fulfillment page')
  const misses = previous.misses.concat(page.misses)
  if (new Set(misses.map((row) => row.id)).size !== misses.length) throw Error('Duplicate order row')
  return { ...previous, misses }
}
