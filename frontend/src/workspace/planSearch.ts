// Match independent words across columns, including copied codes with full-width punctuation.
function fold(value: string) {
  return value.normalize('NFKC').toLowerCase().replace(/[‐‑–—]/g, '-')
}

export function planSearch(query: string) {
  const terms = fold(query).trim().split(/\s+/).filter(Boolean)
  return (fields: (string | undefined | null)[]) => {
    if (!terms.length) return true
    const text = fold(fields.join(' '))
    return terms.every((term) => text.includes(term))
  }
}

export function planPage<T>(list: T[], desired: number, size = 12) {
  const pages = Math.max(1, Math.ceil(list.length / size))
  const page = Math.min(Math.max(desired, 1), pages)
  const start = (page - 1) * size
  return { page, pages, start, rows: list.slice(start, start + size) }
}
