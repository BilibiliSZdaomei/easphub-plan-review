export type Interval = { fromDay: string; toDay: string }

// The queue compares local date strings. Do arithmetic on calendar days so that
// crossing a daylight-saving boundary never adds or drops a date.
const parse = (day: string) => new Date(day + 'T00:00:00Z')
const iso = (date: Date) => date.toISOString().slice(0, 10)

export function shiftDay(day: string, count: number) {
  const d = parse(day)
  d.setUTCDate(d.getUTCDate() + count)
  return d.getUTCFullYear() < 1 || d.getUTCFullYear() > 9999 ? day : iso(d)
}

export function shiftMonth(day: string, count: number) {
  const d = parse(day)
  const n = d.getUTCDate()
  d.setUTCMonth(d.getUTCMonth() + count + 1, 0)
  d.setUTCDate(Math.min(n, d.getUTCDate()))
  return d.getUTCFullYear() < 1 || d.getUTCFullYear() > 9999 ? day : iso(d)
}

export function monthDays(day: string) {
  const start = day.slice(0, 8) + '01'
  const offset = (parse(start).getUTCDay() + 6) % 7
  return Array.from({ length: 42 }, (_, i) => {
    const date = shiftDay(start, i - offset)
    return i !== offset && date === start ? '' : date
  })
}

export function recentRanges(today: string) {
  const month = today.slice(0, 8) + '01'
  return {
    today: { fromDay: today, toDay: today },
    week: { fromDay: shiftDay(today, -6), toDay: today },
    recent: { fromDay: shiftDay(today, -29), toDay: today },
    month: { fromDay: month, toDay: today },
    previous: { fromDay: shiftMonth(month, -1), toDay: shiftDay(month, -1) },
  }
}

export function betweenDates(a: string, b: string): Interval {
  return a <= b ? { fromDay: a, toDay: b } : { fromDay: b, toDay: a }
}
