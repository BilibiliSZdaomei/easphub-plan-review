// Display preferences should not prevent reading or editing a plan in a
// locked-down browser or when another application has filled the quota.
export function saved(key:string){
  try{return localStorage.getItem(key)}catch{return null}
}
export function remember(key:string,value:string){
  try{localStorage.setItem(key,value)}catch{ /* The active tab keeps its choice. */ }
}
