import { compare } from './coverage'
self.onmessage = async ({ data }) => {
  try {
    postMessage({ result: await compare(data.file, data.country, data.codes) })
  } catch (e) {
    postMessage({ error: (e as Error).message })
  }
}
