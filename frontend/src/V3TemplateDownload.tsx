import {getLanguage, systemText, tr} from './i18n'
import {useState} from 'react'
import FileDownloadLink from './FileDownloadLink'
import {BASE,localDay} from './api'

export default function V3TemplateDownload({versionId,warehouse,chooseMonth=false}: {versionId?:string;warehouse?:string;chooseMonth?:boolean}){
  const [month,setMonth]=useState(()=>localDay(new Date().toISOString()).slice(0,7))
  const params=new URLSearchParams({kind:'v3'})
  if(getLanguage()==='en')params.set('lang','en')
  if(versionId)params.set('version_id',versionId)
  else if(warehouse)params.set('warehouse',warehouse)
  if(chooseMonth)params.set('period',month)
  const valid=!chooseMonth||/^\d{4}-\d{2}$/.test(month)
  return <>
    {chooseMonth&&<label className="template-month">{systemText("模板月份")}<input type="month" required value={month} onChange={e=>setMonth(e.target.value)}/></label>}
    <FileDownloadLink className={versionId?'text-button':'secondary'} filename="Plan-review.xlsx" iconSize={versionId?14:15} href={valid?BASE+'/template?'+params:undefined}>
      {versionId?tr('完整计划模板','Full plan template'):tr('下载审核模板','Download review template')}
    </FileDownloadLink>
  </>
}
