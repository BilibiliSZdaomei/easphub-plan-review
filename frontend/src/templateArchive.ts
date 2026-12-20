// A regular XLSX, with only the final three ZIP bodies omitted on the wire.
// The server supplies all the original headers, CRCs, formats and workbook data.
export type Catalog = {key:string, parts:Blob[]}
type Manifest = {
  key:string, hash:string, prefix:number, dynamic:number, headers:number[], sizes:number[],
  sheets:string[], strings:string | null, crc:number, stringsCrc:number
}
const xlsx='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
function check(ok:unknown): asserts ok {
  if(!ok) throw new Error('Invalid template transfer')
}
// HTTP intranet sites may lack SubtleCrypto. In that case check ZIP CRCs
// and the server's CRCs for the framing bytes instead.
const crcTable=Uint32Array.from({length:256},(_,n)=>{
  for(let i=0;i<8;i++)n=(n>>>1)^((n&1)?0xedb88320:0)
  return n
})
async function verify(bytes:Uint8Array<ArrayBuffer>, hash:string|null, crc:number){
  if(!globalThis.crypto?.subtle){
    let value=0xffffffff
    for(let i=0;i<bytes.length;i++)value=(value>>>8)^crcTable[(value^bytes[i])&255]
    check(((~value)>>>0)===crc)
    return
  }
  const digest=await crypto.subtle.digest('SHA-256',bytes)
  check(Array.from(new Uint8Array(digest), b=>b.toString(16).padStart(2,'0')).join('')===hash)
}

async function worksheet(body:Blob, header:DataView, hash:string){
  const length=header.getUint32(22,true)
  check(length>0 && length<=150*1024*1024)
  const stream=body.stream().pipeThrough(new DecompressionStream('gzip'))
  const data=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await new Response(stream).arrayBuffer())
  let pos=0
  function field(){
    const end=data.indexOf('\0',pos)
    check(end>=pos)
    const value=data.slice(pos,end)
    pos=end+1
    return value
  }
  const bytes=new Uint8Array(length)
  const encoder=new TextEncoder()
  let offset=0
  function write(value:string){
    const encoded=encoder.encodeInto(value,bytes.subarray(offset))
    check(encoded.read===value.length)
    offset+=encoded.written
  }
  write(field())
  const count=Number(field())
  check(Number.isInteger(count) && count>0 && count<=80000)
  const shapes=Array.from({length:count},()=>field().split(/([\x01\x02])/))
  for(let row=1;pos<data.length;row++){
    const pattern=shapes[Number(field())]
    check(row<=80000 && pattern)
    const id=String(row)+'"'
    let line=''
    for(const text of pattern) line+=text==='\x01'?id:text==='\x02'?field():text
    write(line)
  }
  check(offset===length)
  await verify(bytes,hash,header.getUint32(14,true))
  const compressed=new Blob([bytes]).stream().pipeThrough(new CompressionStream('gzip'))
  const gzip=await new Response(compressed).blob()
  const head=new DataView(await gzip.slice(0,10).arrayBuffer())
  const tail=new DataView(await gzip.slice(-8).arrayBuffer())
  check(head.getUint32(0)===0x1f8b0800 && tail.getUint32(0,true)===header.getUint32(14,true))
  check(tail.getUint32(4,true)===length)
  return gzip.slice(10,-8)
}

export async function restoreTemplate(input:ArrayBuffer, cache?:Catalog) {
  const size=new DataView(input).getUint32(0,true)
  check(size>0 && size<4096)
  const m:Manifest=JSON.parse(new TextDecoder().decode(new Uint8Array(input,4,size)))
  check(m.headers.length===3 && m.headers.every(n=>n>30 && n<256) && /^(?:[a-f0-9]{64}|[a-f0-9]{192})$/.test(m.key))
  const dynamic=new Uint8Array(input,4+size,m.dynamic)
  await verify(dynamic,m.hash,m.crc)
  const output:BlobPart[]=[dynamic.subarray(0,m.prefix)]
  let i=m.prefix
  const headers=m.headers.map(len=>{
    const head=new DataView(dynamic.buffer,dynamic.byteOffset+i,len)
    check(head.getUint32(0,true)===0x04034b50 && head.getUint16(8,true)===8)
    i+=len
    return head
  })
  // No ZIP64, extra fields or archive comment. A central entry is 16 bytes
  // longer than its local header. Browsers can produce different DEFLATE sizes.
  const directory=new DataView(dynamic.buffer,dynamic.byteOffset+i,dynamic.byteLength-i)
  const end=directory.byteLength-22
  check(directory.getUint32(end,true)===0x06054b50)
  let record=end-m.headers.reduce((sum,n)=>sum+n+16,0)
  let cursor=dynamic.byteOffset+dynamic.byteLength
  let parts:Blob[]=[]
  if(m.sizes.length===0){
    check(cache && cache.key===m.key && cache.parts.length===3)
    parts=cache.parts
  }else{
    check(m.sizes.length===3 || m.sizes.length===1)
    for(const [index,n] of m.sizes.entries()){
      check(n>0 && cursor+n<=input.byteLength)
      const bytes=new Uint8Array(input,cursor,n)
      cursor+=n
      const blob=new Blob([bytes])
      if(index===0){
        await verify(bytes,m.strings,m.stringsCrc)
        parts.push(blob)
      }else{
        parts.push(await worksheet(blob,headers[index],m.sheets[index-1]))
      }
    }
    if(m.sizes.length===1){
      check(cache && m.key.length===192 && cache.key.slice(0,128)===m.key.slice(0,128) && cache.parts.length===3)
      parts.push(cache.parts[1],cache.parts[2])
    }
  }
  check(cursor===input.byteLength)
  let offset=m.prefix
  headers.forEach((head,index)=>{
    const part=parts[index]
    check(directory.getUint32(record,true)===0x02014b50)
    head.setUint32(18,part.size,true)
    directory.setUint32(record+20,part.size,true)
    directory.setUint32(record+42,offset,true)
    output.push(head,part)
    record+=head.byteLength+16
    offset+=head.byteLength+part.size
  })
  check(record===end && offset+directory.byteLength<=32*1024*1024)
  directory.setUint32(end+16,offset,true)
  output.push(directory)
  return {file:new Blob(output,{type:xlsx}),catalog:{key:m.key,parts}}
}
