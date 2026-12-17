// Preserve all workbook entries. Only the two large catalog streams are
// re-encoded. The server verifies their original uncompressed SHA-256 and CRC.
const media = 'application/vnd.easphub.plan-upload-v1'
const marker = '<row r="'
function check(value: unknown): asserts value {
  if (!value) throw new Error('Use regular upload')
}
type Part = {start: number; length: number; raw: number}

function sheets(buffer: ArrayBuffer) {
  const view = new DataView(buffer)
  const u32 = (i: number) => view.getUint32(i, true)
  const u16 = (i: number) => view.getUint16(i, true)
  const end = buffer.byteLength - 22
  check(u32(end) === 0x06054b50 && !u16(end + 20) && !u32(end + 4))
  const count = u16(end + 10)
  let pos = u32(end + 16), total = 0
  check(count <= 5000)
  const found: Part[] = []
  for (let i = 0; i < count; i++) {
    check(u32(pos) === 0x02014b50)
    const n = u16(pos + 28)
    const name = new TextDecoder().decode(new Uint8Array(buffer, pos + 46, n))
    const raw = u32(pos + 24)
    total += raw
    if (/^xl\/worksheets\/sheet[78]\.xml$/.test(name)) {
      const header = u32(pos + 42), length = u32(pos + 20)
      check(u32(header) === 0x04034b50 && !(u16(pos + 8) & 1) && u16(pos + 10) === 8)
      const start = header + 30 + u16(header + 26) + u16(header + 28)
      check(raw <= 140 * 1024 * 1024 && length >= 1024 * 1024 && start + length <= u32(end + 16))
      found.push({start, length, raw})
    }
    pos += 46 + n + u16(pos + 30) + u16(pos + 32)
  }
  check(pos === end && total <= 250 * 1024 * 1024 && found.length === 2)
  return found.sort((a,b) => a.start-b.start)
}

async function encode(file: Blob, part: Part) {
  const stream = file.slice(part.start, part.start + part.length).stream()
    .pipeThrough(new DecompressionStream('deflate-raw'))
  const reader = stream.getReader()
  const bytes = new Uint8Array(part.raw)
  let offset = 0
  try {
    for (;;) {
      const {done, value} = await reader.read()
      if (done) break
      bytes.set(value, offset)
      offset += value.length
    }
  } finally { await reader.cancel() }
  check(offset === part.raw)
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
  const text = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes)
  check(!/[\x00\x01]/.test(text))
  // Encode in small batches to avoid holding another copy of a 120 MB sheet.
  const encoder = new TextEncoder()
  let at = 0, row = 0
  const source = new ReadableStream<Uint8Array<ArrayBuffer>>({
    pull(controller) {
      let batch = ''
      while (at < text.length && batch.length < 256 * 1024) {
        const next = text.indexOf(marker, at)
        const end = next < 0 ? text.length : next
        const line = text.slice(at, end)
        check(line.length <= 1024 * 1024 && row <= 80000)
        if (row) batch += '\0' + line.replaceAll(String(row) + '"', '\x01')
        else batch += line
        at = end + marker.length
        row++
      }
      if (batch) controller.enqueue(encoder.encode(batch))
      if (at >= text.length) controller.close()
    }
  })
  const blob = await new Response(source.pipeThrough(new CompressionStream('gzip'))).blob()
  check(row > 1 && blob.size < part.length)
  return {blob, hash}
}

export async function packPlan(file: File) {
  check(file.size <= 32 * 1024 * 1024)
  const buffer = await file.arrayBuffer()
  const parts = sheets(buffer)
  const meta = new Uint8Array(36 + 2 * 44)
  const view = new DataView(meta.buffer)
  meta.set(new TextEncoder().encode('PRU1'))
  meta.set(new Uint8Array(await crypto.subtle.digest('SHA-256', buffer)), 4)
  const body: BlobPart[] = [meta]
  let at = 0
  for (const [i, part] of parts.entries()) {
    check(at < part.start)
    const {blob, hash} = await encode(file, part)
    const pos = 36 + i * 44
    view.setUint32(pos, part.start, true)
    view.setUint32(pos + 4, part.length, true)
    view.setUint32(pos + 8, blob.size, true)
    meta.set(hash, pos + 12)
    body.push(file.slice(at, part.start), blob)
    at = part.start + part.length
  }
  body.push(file.slice(at))
  const compact = new Blob(body, {type:media})
  check(compact.size < file.size * 0.8)
  return compact
}
