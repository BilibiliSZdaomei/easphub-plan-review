import {postImport} from './api'
import {tr} from './i18n'

type Message = (text:string) => void

async function prepare(file: File, status: Message): Promise<Blob> {
  if (!file.name.toLowerCase().endsWith('.xlsx') || file.size < 8 * 1024 * 1024 ||
      file.size > 32 * 1024 * 1024 || !globalThis.crypto?.subtle ||
      ['localhost','127.0.0.1','[::1]'].includes(location.hostname)) return file
  let worker: Worker | undefined
  let timer: number | undefined
  try {
    new DecompressionStream('deflate-raw')
    new CompressionStream('gzip')
    worker = new Worker(new URL('./planUploadWorker.ts', import.meta.url), {type:'module'})
    const active = worker
    status(tr('正在压缩…','Compressing…'))
    return await new Promise<Blob>(resolve => {
      timer = window.setTimeout(() => resolve(file), 15000)
      active.onmessage = ({data}) => resolve(data instanceof Blob ? data : file)
      active.onmessageerror = active.onerror = () => resolve(file)
      active.postMessage(file)
    })
  } catch {
    return file
  } finally {
    worker?.terminate()
    clearTimeout(timer)
  }
}

export async function uploadPlan(file:File, warehouse:string, version:string, status:Message) {
  function send(body:Blob) {
    const form = new FormData()
    form.append('file', body, file.name)
    form.append('warehouse', warehouse)
    form.append('kind', 'plan')
    form.append('version_id', version)
    status(tr('正在上传…','Uploading…'))
    return postImport(form, percent => status(percent < 100
      ? tr('上传 '+percent+'%', 'Uploading '+percent+'%')
      : tr('正在读取…','Reading…')))
  }
  const body = await prepare(file,status)
  try {
    return await send(body)
  } catch (error) {
    // Only the explicit pre-queue transport rejection is safe to retry.
    if (body === file || (error as {status?:number}).status !== 415) throw error
    return send(file)
  }
}
