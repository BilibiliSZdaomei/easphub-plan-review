export type Plan = {
  batch: string
  version: string
  title: string
  number: string
  warehouse: string
  seq: number
  size: number
}
export type ReadyRound = Plan & { since: string | null; rejected: number; assigned: boolean }
export type Metric = 'mean' | 'median' | 'p90'
export type Timing = { n: number } & Record<Metric, number | null>
export type Phase = 'claim' | 'first' | 'close' | 'resubmit' | 'final'
export type Round = Plan & { matched: number; state: string; submitted: string } & Record<
    Phase,
    number | null
  >
export type Example = Pick<Plan, 'batch' | 'version' | 'title' | 'seq'> & {
  code: string
  name: string
  status: string
  mode: string
  edits: number
  lag: number | null
  sample: number | null
  trial: boolean
}
export type Group = {
  lines: number
  reviewed: number
  revised: number
  exceptions: number
  declined: number
  trial: number
  quick: number
  bulk: number
  automatic: number
  measured: number
  lag: Timing
  active: Timing
  load: Timing
  examples: Example[]
}
export type Dimension = 'tags' | 'material' | 'local' | 'signals'
export type Category = Group & { key: string }
export type FocusKey = 'revised' | 'exceptions' | 'declined' | 'measured' | ''
export type FocusRow = Example & { first: string; handoff: boolean; signals: string[] }
export type ReviewReport = {
  total: Group
  rounds: Round[]
  missing: number
  transfers: Timing
  times: Record<Phase, Timing>
  detail: {
    key: FocusKey
    total: number
    page: number
    pages: number
    signals: [string, number][]
    rows: FocusRow[]
  }
  groups: Record<Dimension, Category[]>
}
