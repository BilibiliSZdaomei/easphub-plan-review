import assert from 'node:assert/strict'
import test from 'node:test'
import { compare } from './coverage.ts'
const file = (text) =>
  new Blob([
    '\ufeff订单记录ID,供货台账,审核日期,物料编码,用途分类,剔除位掩码,共同截止内有效行,本仓判定1满足0不满足,合仓判定1满足0不满足,备注\r\n' +
      text,
  ])
test('count distinct order lines, preserve leading zeroes and exclude other markets, outside and masked', async () => {
  const csv =
    'a,英国,2026-10-01,001,备件,0,1,0,1,"a,b\nc""d"\r\na,英国,2026-10-01,001,备件,0,1,0,1,\r\nb,德国,2026-10-01,001,备件,0,1,0,1,\r\nc,英国,2026-10-01,002,备件,1,1,0,0,\r\nd,英国,2026-10-02,003,备件,0,0,0,0,'
  const x = await compare(file(csv), '英国', ['1'])
  assert.deepEqual(x.skipped, { duplicates: 1, excluded: 2, other: 1, unknown: 0 })
  assert.equal(x.items[0].present, false)
  assert.equal(x.items[0].hits, 1)
  assert.equal((await compare(file(csv), '德国', ['001'])).misses, 0)
  await assert.rejects(compare(file(csv + '\na,英国,2026-10-01,001,备件,0,1,1,1,'), '英国', []))
})
