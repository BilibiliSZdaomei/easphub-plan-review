export const countries: Record<string, string> = {
  GB: '英国',
  UK: '英国',
  NL: '荷兰',
  DE: '德国',
  FR: '法国',
  PL: '波兰',
  CH: '瑞士',
  IT: '意大利',
  SE: '瑞典',
  ES: '西班牙',
  UZ: '乌兹',
}
type Skipped = { other: number; excluded: number; unknown: number; duplicates: number }
export type Coverage = {
  total: number
  eligible: number
  misses: number
  skipped: Skipped
  start: string
  end: string
  items: { code: string; hits: number; last: string; present: boolean }[]
}

export async function compare(file: Blob, market: string, codes: string[]): Promise<Coverage> {
  const own = ['英国', '荷兰', '乌兹'].includes(market)
  const headers = [
    ['订单记录ID', 'Order record ID'],
    ['供货台账', 'Supplying market'],
    ['审核日期', 'Approval date'],
    ['物料编码', 'Part number'],
    ['用途分类', 'Usage category'],
    ['剔除位掩码', 'Exclusion bitmask'],
    ['共同截止内有效行', 'Valid within cutoff'],
    own
      ? ['本仓判定1满足0不满足', 'Own warehouse result (1=yes, 0=no)']
      : ['合仓判定1满足0不满足', 'Combined result (1=yes, 0=no)'],
  ]
  const normal = (code: string) => code.trim().toLowerCase()
  const planned = new Set(codes.map(normal))
  const seen = new Map<string, string>()
  const parts = new Map<string, Coverage['items'][number]>()
  const skipped = { other: 0, excluded: 0, unknown: 0, duplicates: 0 }
  let eligible = 0,
    total = 0,
    misses = 0,
    start = '',
    end = ''
  let indices: number[] | undefined,
    cols = 0
  function row(values: string[]) {
    if (values.length === 1 && !values[0].trim()) return
    if (!indices) {
      indices = headers.map((names) => values.findIndex((h) => names.includes(h.trim())))
      if (indices.some((i) => i < 0)) throw Error('header')
      cols = values.length
      return
    }
    if (cols !== values.length) throw Error('columns')
    total++
    const [id, supply, day, code, category, mask, valid, hit] = indices.map((i) => values[i].trim())
    if (supply !== market) {
      skipped.other++
      return
    }
    if (category !== '备件' || mask !== '0' || valid !== '1') {
      skipped.excluded++
      return
    }
    if (!id || !code || !/^\d{4}-\d\d-\d\d$/.test(day)) throw Error('row')
    const stamp = JSON.stringify([code, day, hit])
    if (seen.has(id)) {
      if (seen.get(id) !== stamp) throw Error('conflict')
      skipped.duplicates++
      return
    }
    seen.set(id, stamp)
    if (!start || start > day) start = day
    if (end < day) end = day
    eligible++
    if (hit !== '0') {
      if (hit !== '1') skipped.unknown++
      return
    }
    misses++
    const key = normal(code)
    const entry = parts.get(key) || { code, hits: 0, last: day, present: planned.has(key) }
    entry.hits++
    if (entry.last < day) entry.last = day
    parts.set(key, entry)
  }
  // Keep CSV quoting state across chunks, including embedded newlines and escaped quote pairs.
  const reader = file
    .stream()
    .pipeThrough(new TextDecoderStream('utf-8', { fatal: true }))
    .getReader()
  let field = '',
    values: string[] = [],
    quoted = false,
    after = false
  const finish = () => {
    values.push(field)
    field = ''
    after = false
  }
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    for (const ch of value) {
      if (quoted) {
        if (ch === '"') {
          quoted = false
          after = true
        } else field += ch
      } else if (ch === '"' && after) {
        field += '"'
        quoted = true
        after = false
      } else if (ch === '"' && !field) {
        quoted = true
      } else if (ch === ',') finish()
      else if (ch === '\n') {
        finish()
        row(values)
        values = []
      } else if (ch !== '\r') {
        if (after) throw Error('csv')
        field += ch
      }
    }
  }
  if (quoted) throw Error('csv')
  if (field || values.length) {
    finish()
    row(values)
  }
  if (!indices) throw Error('header')
  return {
    total,
    eligible,
    misses,
    skipped,
    start,
    end,
    items: [...parts.values()].sort(
      (a, b) => b.hits - a.hits || b.last.localeCompare(a.last) || a.code.localeCompare(b.code),
    ),
  }
}
