import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import test from 'node:test'
import { crc32, deflateRawSync, gzipSync, inflateRawSync } from 'node:zlib'
import { restoreTemplate } from './templateArchive.ts'

const sha = data => createHash('sha256').update(data).digest('hex')
const sheets = ['示例', '0'].map(value => ({
  xml: Buffer.from('<sheet><row r="1"><c r="A1"><v>' + value + '</v></c></row></sheet>'),
  body: gzipSync(['<sheet>', '1', '<row r="\x01><c r="A\x01><v>\x02</v></c></row></sheet>', '0', value, ''].join('\0'))
}))
const strings = Buffer.from('sample')
const parts = [strings, ...sheets.map(s => s.xml)]
const streams = [deflateRawSync(strings), ...sheets.map(s => s.body)]

function transfer(cached = false, key = sha('original')) {
  const headers = parts.map((xml, i) => {
    const header = Buffer.alloc(31)
    header.writeUInt32LE(0x04034b50)
    header.writeUInt16LE(8, 8)
    header.writeUInt32LE(crc32(xml), 14)
    header.writeUInt32LE(xml.length, 22)
    header.writeUInt16LE(1, 26)
    header[30] = 65 + i
    return header
  })
  const directory = Buffer.alloc(47 * 3 + 22)
  headers.forEach((head, i) => {
    directory.writeUInt32LE(0x02014b50, i * 47)
    head.copy(directory, i * 47 + 6, 4, 30)
    directory[i * 47 + 46] = head[30]
  })
  directory.writeUInt32LE(0x06054b50, 141)
  directory.writeUInt16LE(3, 149)
  directory.writeUInt16LE(3, 151)
  directory.writeUInt32LE(141, 153)
  const dynamic = Buffer.concat([...headers, directory])
  const bodies = cached === 'sheets' ? [streams[0]] : cached ? [] : streams
  const meta = Buffer.from(JSON.stringify({
    key, hash: sha(dynamic), prefix: 0, dynamic: dynamic.length,
    headers: headers.map(h => h.length), sizes: bodies.map(b => b.length),
    sheets: sheets.map(s => sha(s.xml)), strings: sha(streams[0]),
    crc: crc32(dynamic), stringsCrc: crc32(streams[0])
  }))
  const length = Buffer.alloc(4)
  length.writeUInt32LE(meta.length)
  return Uint8Array.from(Buffer.concat([length, meta, dynamic, ...bodies])).buffer
}

test('reconstruct worksheet bodies and central directory on first and repeat downloads', async () => {
  const { file, catalog } = await restoreTemplate(transfer())
  const cached = await restoreTemplate(transfer(true), catalog)
  const bytes = Buffer.from(await file.arrayBuffer())
  assert.deepEqual(Buffer.from(await cached.file.arrayBuffer()), bytes)
  let cursor = 0
  const directory = bytes.readUInt32LE(bytes.length - 6)
  parts.forEach((xml, i) => {
    const length = bytes.readUInt32LE(cursor + 18)
    assert.equal(bytes.readUInt32LE(directory + i * 47 + 20), length)
    assert.equal(bytes.readUInt32LE(directory + i * 47 + 42), cursor)
    cursor += 31
    assert.deepEqual(inflateRawSync(bytes.subarray(cursor, cursor + length)), xml)
    cursor += length
  })
  assert.equal(cursor, directory)
})

test('incomplete data, bad checksums and outdated catalog must trigger a regular download', async () => {
  const { catalog } = await restoreTemplate(transfer())
  await assert.rejects(restoreTemplate(transfer(true), { ...catalog, key: sha('old') }))
  await assert.rejects(restoreTemplate(transfer(true)))
  await assert.rejects(restoreTemplate(transfer().slice(0, -1)))
  const data = Buffer.from(transfer())
  data[4 + data.readUInt32LE() + 30] ^= 1
  await assert.rejects(restoreTemplate(data.buffer))
})

test('upload cache can replace only the sanitized string table, never different price or volume rows', async () => {
  const pair = sheets.map(s=>sha(s.xml)).join('')
  const key = pair + sha(strings)
  const {file, catalog} = await restoreTemplate(transfer(false, key))
  const uploaded = {key:pair + sha('user notes'), parts:[new Blob(['private']), ...catalog.parts.slice(1)]}
  const saved = await restoreTemplate(transfer('sheets', key), uploaded)
  const repeated = await restoreTemplate(transfer(true, key), saved.catalog)
  assert.deepEqual(await saved.file.arrayBuffer(), await file.arrayBuffer())
  assert.deepEqual(await repeated.file.arrayBuffer(), await file.arrayBuffer())
  await assert.rejects(restoreTemplate(transfer(true, key), uploaded))
  await assert.rejects(restoreTemplate(transfer('sheets', key), {...uploaded, key:sha('changed') + key.slice(64)}))
  await assert.rejects(restoreTemplate(transfer('sheets', key)))
})
