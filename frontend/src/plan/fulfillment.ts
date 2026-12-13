// The order service owns the population. Never infer net eligibility from remarks or raw stock levels.
export const markets: Record<string, string> = {
  GB: '英国',
  UK: '英国',
  NL: '荷兰',
  DE: '德国',
  FR: '法国',
  PL: '波兰',
  IT: '意大利',
  ES: '西班牙',
  CH: '瑞士',
  SE: '瑞典',
  UZ: '乌兹',
}
export const ownStock = (country: string) => ['英国', '荷兰', '乌兹'].includes(country)
export type LedgerRow = { id: string; day: string; order: string; flag: 0 | 1 | null }
export type Page = {
  snapshot: string
  fields: string[]
  rows: unknown[][]
  total: number
  page: number
  size: number
}
export function extract(page: Page, country: string, sku: string): LedgerRow[] {
  const names = [
    '订单记录ID',
    '供货台账',
    '审核日期',
    '订单号',
    '物料编码',
    ownStock(country) ? '本仓判定1满足0不满足' : '合仓判定1满足0不满足',
    '用途分类',
    '剔除位掩码',
    '共同截止内有效行',
  ]
  const ix = names.map((n) => page.fields.indexOf(n))
  if (ix.some((i) => i < 0)) throw Error('columns')
  return page.rows.map((row) => {
    const [id, market, day, order, code, flag, category, mask, inScope] = ix.map((i) => row[i])
    if (
      !id ||
      market !== country ||
      code !== sku ||
      category !== '备件' ||
      mask !== 0 ||
      inScope !== 1 ||
      !/^\d{4}-\d\d-\d\d$/.test(String(day))
    )
      throw Error('scope')
    return {
      id: String(id),
      day: String(day),
      order: String(order),
      flag: flag === 0 ? 0 : flag === 1 ? 1 : null,
    }
  })
}
export function counts(rows: LedgerRow[]) {
  const missed = rows.filter((r) => r.flag === 0)
  const met = rows.filter((r) => r.flag === 1).length
  const known = met + missed.length
  return {
    met,
    missed,
    unknown: rows.length - known,
    known,
    percent: known && known === rows.length ? ((100 * met) / known).toFixed(1) + '%' : null,
  }
}
export function recent(rows: LedgerRow[], cutoff: string, days: number) {
  const start = new Date(Date.parse(cutoff + 'T00:00:00Z') - (days - 1) * 86400000).toISOString().slice(0, 10)
  if (rows.some((r) => r.day > cutoff)) throw Error('cutoff')
  return { start, ...counts(rows.filter((r) => r.day >= start)) }
}
