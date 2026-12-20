export type Counts = {
  total: number
  pending: number
  partial: number
  done: number
  unknown: number
  invalid: number
  zero: number
}
export type Round = Counts & {
  id: string
  seq: number
  revision: number
  verified: boolean
  at: string | null
}
export type OrderSummary = Counts & { latest: Round; stamp: string }
export type Line = {
  id: string
  air_check?: string[]
  code: string
  name: string
  unit: string
  state: Exclude<keyof Counts, 'total'>
  sea: string | null
  air: string | null
  ordered_sea: string
  ordered_air: string
  left_sea: string | null
  left_air: string | null
}
export type Entry = {
  id: string
  seq: number
  kind: 'record' | 'undo' | 'verify'
  actor: string
  at: string
  date: string | null
  reference?: string
  note?: string
  reverses?: string
  lines: Array<{ erp_line?:string; confirmed_split?:boolean; id: string; code: string; unit: string; sea: string; air: string }>
}
export type Report = {
  version_id: string
  number: string
  title: string
  can_edit: boolean
  rounds: Round[]
  rows: Line[]
  history: Entry[]
  totals: OrderSummary
}
export const pending = (c: Counts) => c.pending + c.partial
export const isPending = (r: Line) => r.state === 'pending' || r.state === 'partial'
