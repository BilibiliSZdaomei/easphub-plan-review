import { test } from 'node:test'
import assert from 'node:assert/strict'
import { extract, recent } from './fulfillment.ts'
const fields = [
  '订单记录ID',
  '供货台账',
  '审核日期',
  '订单号',
  '物料编码',
  '本仓判定1满足0不满足',
  '合仓判定1满足0不满足',
  '用途分类',
  '剔除位掩码',
  '共同截止内有效行',
]
const sample = (country, day, flag = 1) => ({
  fields,
  rows: [['r', country, day, 'order', '01', flag, 0, '备件', 0, 1]],
})
test('fulfillment uses exact part, net scope, market-specific primary warehouse and inclusive dates', () => {
  const row = (country, date, flag) => extract(sample(country, date, flag), country, '01')[0]
  const range = (...items) => recent(items, '2024-03-01', 30)
  assert.equal(range(row('英国', '2024-02-01')).percent, '100.0%')
  assert.equal(range(row('英国', '2024-01-31')).percent, null)
  assert.equal(range(row('英国', '2024-02-01', null)).percent, null)
  assert.equal(range(row('德国', '2024-02-01')).percent, '0.0%')
  assert.throws(() => extract(sample('英国', '2024-02-02'), '英国', '1'))
  assert.throws(() => extract(sample('英国', '2024-02-02'), '德国', '01'))
  const invalid = sample('英国', '2024-02-01')
  invalid.rows[0][8] = 1
  assert.throws(() => extract(invalid, '英国', '01'))
})
