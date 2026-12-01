import {tr} from './i18n'

export const kinds = ['maintenance','fluids','accessories'] as const
export type Kind = typeof kinds[number]
const listNames = {
  maintenance:['保养件清单','Maintenance parts'],
  fluids:['油液清单','Fluids'],
  accessories:['用品精品清单','Accessories'],
} as const
export const listName = (kind:Kind) => tr(listNames[kind][0],listNames[kind][1])
const englishColumns:Record<string,string> = {
  '物料描述':'Material description','项目':'Item','保养里程':'Service mileage','保养周期':'Service interval',
  '备注':'Notes','是否启用':'Enabled','采购渠道':'Purchasing channel','备注1':'Additional notes',
  '物料编码':'Material code','备件名称 英文':'Part name (English)','当地物料编码':'Local material code',
  '单位':'Unit','是否危险品':'Dangerous goods','是否订购':'Orderable','订单类型':'Order type',
  'DMS备件名称':'DMS part name','手册编号':'Manual number','适用车系':'Vehicle series',
  '服务范围':'Service scope','最小包装数':'Minimum pack size','所属地区':'Region','备件分类':'Part category','备件类型':'Part type',
}
export const columnLabel = (name:string) => tr(name,englishColumns[name]||name)
export type Counts = Record<Kind,number>
export type Values = Record<string,string|number|boolean|null>
export type Entry = {id:string;values:Values}

export const endpoint = (id:string,kind?:Kind) => '/catalogs/'+encodeURIComponent(id)+(kind?'/'+kind:'')
