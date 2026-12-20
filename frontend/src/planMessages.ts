import {getLanguage, systemText, systemMessage, tr} from './i18n'

const receiptText:Record<string,string>={
  '计划量不能使用百分比，请改为数量格式并核对数值':'Enter a quantity instead of a percentage. Check the number after changing the cell format.',
  '计划量不能为负数':'Plan quantities cannot be negative.',
  '请核对原值，填非负数量，公式先重算并保存':'Check the value and enter a non-negative quantity. Recalculate formulas and save the file.',
  '公式没有缓存，请在Excel重新计算并保存':'The formula has no saved result. Recalculate and save it in Excel.',
  '外部引用公式不接受，请提供核实后的数值':'Replace external references with verified values.',
  '调整后空运量须为非负数':'Revised air quantity must be non-negative.',
  '在「海运调整后数量」填写非负数量或留空，公式请重新计算后保存':'Enter a non-negative sea quantity or leave it blank. Recalculate formulas before saving.',
  '在「空运调整后数量」填写非负数量或留空，公式请重新计算后保存':'Enter a non-negative air quantity or leave it blank. Recalculate formulas before saving.',
  '调整后海运量须为非负数':'Revised sea quantity must be non-negative.',
  '在「调整后计划」填写非负数量或留空，公式请重新计算后保存':'Enter a non-negative revised quantity or leave it blank. Recalculate formulas before saving.',
  '请核对并填写 1130 未清数量（在途＋在订－缺货），无则填 0':'Enter net outstanding (in transit + on order − shortages), or 0 for none.',
  '核对源文件后重新导入':'Check the source file and import it again.',
}
// Only generated recommendations and validation messages use these patterns.
// Captured quantities, material numbers and reviewer comments remain verbatim.
const quantityRules: [string, string][] = [
  ['必填，请填写非负数量，无则填 0',' is required. Enter a non-negative quantity, or 0 for none.'],
  ['缺失，请补齐来源数据',' is missing. Complete the source data.'],
  ['不能为负数',' cannot be negative.'],
  ['不符合订货步长',' must be a multiple of the order increment.'],
  ['应填写非负数',' must be a non-negative number.'],
]
export function planMessage(message: string): string {
  if (!message || getLanguage() !== 'en') return message
  if (Object.prototype.hasOwnProperty.call(receiptText,message)) return receiptText[message]
  const exact = systemText(message)
  if (exact !== message) return exact
  const returned = '上轮要求修改 · '
  if (message.startsWith(returned)) return 'Changes requested in the last review · '+message.slice(returned.length)
  if (message.includes('；')) return message.split('；').map(planMessage).join('; ')
  const advice = /^(备货多，建议减少|备货少，建议增加)([\d,.]+)(.*)$/.exec(message)
  if (advice) {
    const action = advice[1] === '备货多，建议减少' ? 'Excess stock. Reduce by' : 'Low stock. Increase by'
    return [action, advice[2], advice[3]].filter(Boolean).join(' ')
  }
  for (const [ending,english] of quantityRules) {
    if (message.endsWith(ending)) return systemText(message.slice(0,-ending.length))+english
  }
  const separator = message.indexOf('：')
  if (separator > 0) {
    const first = message.slice(0,separator), rest = message.slice(separator+1)
    const translated = systemText(rest)
    if (translated !== rest) return systemText(first)+': '+translated
  }
  return systemMessage(message)
}

const enumColumns = new Set(['status','decision','delay_replenishment','is_key_model','override','quantity_status','maintenance','small','adjusted_decision'])
const sizeFlags = new Set(['高单价大体积','高单价','大体积','大金额','中金额','高金额','高价值','大金额、大体积','高单价、大体积'])
export function tableDisplay(key:string, value:unknown):string {
  const text = String(value ?? '')
  if (key === 'air_allowed') return text === '冲突' ? tr('冲突','Conflict') : text === '否' ? tr('否','No') : text === '是' ? tr('是','Yes') : text ? tr('无数据','No data') : ''
  if (key === 'sales_trend' && getLanguage() === 'en') {
    const changes: Record<string,string> = { '增加':'Up', '减少':'Down', '持平':'Stable', '无销量':'No sales' }
    const match = /^(增加|减少)([\d.]+%)以上$/.exec(text)
    return match ? changes[match[1]] + ' ≥ ' + match[2] : changes[text] || text
  }
  if (key==='size') return sizeFlags.has(text) ? systemText(text) : text.split('、').map(t=>sizeFlags.has(t) ? systemText(t) : t).join(tr('、',', '))
  if (key==='attention' || key==='advice' || key==='adjusted_decision' || key==='turnover_warning') return planMessage(text)
  return enumColumns.has(key) ? systemText(text) : text
}
