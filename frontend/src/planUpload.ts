import {postImport} from './api'
import {tr} from './i18n'
import type {Catalog} from './templateArchive'
import {uploadCacheWriter} from './templateDownload'

type Message = (text:string) => void
type Prepared = {compact:Blob;catalog?:Catalog}

async function prepare(file: File, status: Message): Promise<Prepared> {
  const plain = {compact:file}
  if (!file.name.toLowerCase().endsWith('.xlsx') || file.size < 8 * 1024 * 1024 ||
      file.size > 32 * 1024 * 1024 || !globalThis.crypto?.subtle ||
      ['localhost','127.0.0.1','[::1]'].includes(location.hostname)) return plain
  let worker: Worker | undefined
  let timer: number | undefined
  try {
    new DecompressionStream('deflate-raw')
    new CompressionStream('gzip')
    worker = new Worker(new URL('./planUploadWorker.ts', import.meta.url), {type:'module'})
    const active = worker
    status(tr('正在压缩…','Compressing…'))
    return await new Promise<Prepared>(resolve => {
      timer = window.setTimeout(() => resolve(plain), 15000)
      active.onmessage = ({data}) => resolve(data?.compact instanceof Blob ? data : plain)
      active.onmessageerror = active.onerror = () => resolve(plain)
      active.postMessage(file)
    })
  } catch {
    return plain
  } finally {
    worker?.terminate()
    clearTimeout(timer)
  }
}

const retryKeys = new WeakMap<File,{version:string;key:string}>()

export async function uploadPlan(file:File, warehouse:string, version:string, status:Message) {
  const previous = retryKeys.get(file)
  const key = previous?.version === version ? previous.key : crypto.randomUUID()
  retryKeys.set(file,{version,key})
  function send(body:Blob) {
    const form = new FormData()
    form.append('file', body, file.name)
    form.append('warehouse', warehouse)
    form.append('kind', 'plan')
    form.append('version_id', version)
    status(tr('正在上传…','Uploading…'))
    return postImport(form, percent => status(percent < 100
      ? tr('上传 '+percent+'%', 'Uploading '+percent+'%')
      : tr('正在读取…','Reading…')),key)
  }
  const remember = uploadCacheWriter()
  const {compact:body,catalog} = await prepare(file,status)
  try {
    const result = await send(body)
    retryKeys.delete(file)
    if (catalog) remember(catalog)
    return result
  } catch (error) {
    // Only the explicit pre-queue transport rejection is safe to retry.
    if (body === file || (error as {status?:number}).status !== 415) throw error
    const result = await send(file)
    retryKeys.delete(file)
    return result
  }
}
