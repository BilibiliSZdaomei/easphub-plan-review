import {getLanguage, systemText, tr} from './i18n'
import {useState} from 'react'
import FileDownloadLink from './FileDownloadLink'
import {BASE,localDay} from './api'

const rowOptions = [100, 500, 1000, 2000]

export default function V3TemplateDownload({versionId,warehouse,chooseMonth=false}: {versionId?:string;warehouse?:string;chooseMonth?:boolean}){
  const [month,setMonth]=useState(()=>localDay(new Date().toISOString()).slice(0,7))
  const [rows,setRows]=useState(String(rowOptions[0]))
  const params=new URLSearchParams({kind:'v3',rows})
  const quantity=new URLSearchParams({kind:'plan',rows})
  if(getLanguage()==='en'){
    params.set('lang','en')
    quantity.set('lang','en')
  }
  if(versionId)params.set('version_id',versionId)
  else if(warehouse)params.set('warehouse',warehouse)
  if(chooseMonth)params.set('period',month)
  const valid=!chooseMonth||/^\d{4}-\d{2}$/.test(month)
  return <>
    {chooseMonth&&<label className="template-month">{systemText("模板月份")}<input type="month" required value={month} onChange={e=>setMonth(e.target.value)}/></label>}
    <label className="template-rows">
      {tr('模板行数','Template rows')}
      <select value={rows} aria-label={tr('模板行数','Template rows')} onChange={event=>setRows(event.target.value)}>
        {rowOptions.map(n=><option value={n} key={n}>{n}</option>)}
      </select>
    </label>
    <FileDownloadLink template className={versionId?'text-button':'secondary'} filename={`Plan-review-${rows}rows.xlsx`} iconSize={versionId?14:15} href={valid?BASE+'/template?'+params:undefined}>
      {versionId?tr('完整计划模板','Full plan template'):tr('下载审核模板','Download review template')}
    </FileDownloadLink>
    {versionId&&<FileDownloadLink className="text-button" filename={`Plan-quantity-update-${rows}rows.xlsx`} href={BASE+'/template?'+quantity}>
      {systemText("仅更新数量模板")}
    </FileDownloadLink>}
  </>
}
