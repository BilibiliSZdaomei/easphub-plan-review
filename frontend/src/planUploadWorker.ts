import {packPlan} from './planUploadArchive'

self.onmessage = async ({data}: MessageEvent<File>) => {
  try {
    self.postMessage(await packPlan(data))
  } catch {
    self.postMessage(null)
  }
}
