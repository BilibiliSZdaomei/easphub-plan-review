import {restoreTemplate, type Catalog} from './templateArchive'

self.onmessage=async({data}:MessageEvent<{bytes:ArrayBuffer,cache?:Catalog}>)=>{
  try{
    self.postMessage(await restoreTemplate(data.bytes,data.cache))
  }catch{
    self.postMessage(null)
  }
}
