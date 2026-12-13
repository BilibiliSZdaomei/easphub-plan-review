import type { Timing } from './reviewReport'
import { tr as t } from './i18n'
import { label } from './workRecordFields'

export type Lens = 'materials' | 'rules' | 'collaboration' | 'experience' | 'versions' | 'outcomes'
export type Query = {
  analysis?: Lens | ''
  dimension?: string
  standard?: string
  size?: string
  warehouse?: string
}
export type Choices = { standards: string[]; warehouses: string[]; local: string[]; material: string[] }
export const restricted = (lens: string) => ['experience', 'versions', 'outcomes'].includes(lens)
export const dimensions = [
  'tags',
  'material',
  'local',
  'transport',
  'value',
  'sales',
  'stock',
  'market',
  'warehouse',
  'standard',
  'signals',
  'formula',
  'decision',
]
const titles: Record<string, [string, string]> = {
  materials: ['物料分析', 'Materials'],
  rules: ['规则有效性', 'Rules'],
  collaboration: ['协作分析', 'Collaboration'],
  experience: ['产品体验', 'Experience'],
  versions: ['版本对比', 'Releases'],
  outcomes: ['放行跟踪', 'Outcomes'],
  ordinary: ['普通件（未标记）', 'Untagged parts'],
  transport: ['运输方式', 'Transport'],
  value: ['货值', 'Unit value'],
  sales: ['有无销量', 'Sales history'],
  stock: ['现有库存', 'Stock level'],
  market: ['国家 / 市场', 'Market'],
  warehouse: ['仓库', 'Warehouse'],
  standard: ['审核标准', 'Standard'],
  formula: ['计算规则', 'Rule ID'],
  decision: ['复审决定', 'Decision'],
  mixed: ['海空混合', 'Sea and air'],
  air: ['空运', 'Air'],
  sea: ['海运', 'Sea'],
  none: ['无计划量', 'No quantity'],
  unknown: ['数据不足', 'Unavailable'],
  high: ['偏高', 'High'],
  medium: ['中等', 'Medium'],
  low: ['偏低', 'Low'],
  within: ['区间内', 'In range'],
  selling: ['有销量', 'Has sales'],
  noSales: ['无销量', 'No sales'],
  unspecified: ['未填写', 'Unspecified'],
  format: ['文件格式', 'File format'],
  mapping: ['模板或字段', 'Template or fields'],
  duplicate: ['重复数据', 'Duplicates'],
  quantity: ['数量格式', 'Quantities'],
  capacity: ['文件大小', 'Size limit'],
}
export const title = (key: string) => (titles[key] ? t(...titles[key]) : label(key))
export type Totals = {
  lines: number
  decided: number
  ended: number
  returns: number
  exceptions: number
  revised: number
  active: Timing
  covered: number
  missing: number
  trials: number
  suggestions: number
  adopted: number
  adjusted: number
  alertDecisions: number
  alerted: number
  changed: number
  direct: number
  rechecked: number
  repeated: number
  trialPairs: number
  trialAdopted: number
  first: number
  passed: number
  complete: number
  roundsBack: number
  fixed: number
  resolved: number
  notes: number
  paired: number
  unchanged: number
  explanationOnly: number
  comparable: number
  same: number
  released: number
  early: number
  reasons: [string, number][]
  lead: Timing
  hours: number
  observed: number
  sales: number
  stock: number
  demand: number
  filled: number
  days: number
}
export type Example = Totals & {
  batch: string
  version: string
  code: string
  name: string
  seq: number
  number: string
  warehouse: string
  edits: number
}
export type Activity = Record<string, number>
export type VisitSummary = { versions: number; usage: Activity; complete: Activity }
export type Product = {
  kind: 'experience' | 'versions'
  total: VisitSummary
  eligible: number
  mixed: number
  cutoff: string
  groups: (VisitSummary & { key: string })[]
  imports: { files: number; blocked: number; reasons: [string, number][] }
}
export type Report = {
  kind: 'materials' | 'rules' | 'collaboration' | 'outcomes'
  total: Totals
  groups: (Totals & {
    key: string
    evidence?: (Pick<Example, 'version' | 'code' | 'batch' | 'seq' | 'number' | 'name' | 'edits'> & {
      status: string
      returned: boolean
    })[]
  })[]
  frequent: Example[]
  hard: Example[]
}
export type Analysis = Report | Product
export type Locate = (batch: string, version: string, code: string) => void
export const num = (n: number) => Number((n || 0).toFixed(2)).toLocaleString()
export const ratio = (n: number, d: number) => (d ? num(((n || 0) / d) * 100) + '%' : '—')
export const fraction = (n: number, d: number) =>
  d ? num(n) + ' / ' + num(d) : t('暂无可比样本', 'No eligible samples')
