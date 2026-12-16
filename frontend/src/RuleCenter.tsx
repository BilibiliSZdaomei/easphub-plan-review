import {systemText, warehouseName, tr} from './i18n'
import {usesOpenOrders} from './stockBasis'
import WarehouseLabel from './WarehouseLabel'
import {useState,useEffect,useRef} from 'react'
import {Plus,FlaskConical,Send,Save,ArrowLeft,Trash2,CirclePause} from 'lucide-react'
import {api,date} from './api'
import {canReview} from './roles'
import TrialImpact from './TrialImpact'
import RemovalDialog from './RemovalDialog'
import ReviewPendingLabel from './ReviewPendingLabel'
import {Modal,Notice,Badge,Busy} from './ui'
import SnapshotPicker,{sortSnapshots} from './SnapshotPicker'

import CreateRule,{RuleFields,collectPackage,initialSource,overrideText,RuleScopeLabel,type Warehouse} from './RuleForm'
import MaterialStandards from './MaterialStandards'
import DmsLibrary from './dms/DmsLibrary'

function deletionReason(code:string){
 switch(code){
  case 'ACTIVE':return tr('现行标准正在使用','The active standard is in use')
  case 'REFERENCED':return tr('已有计划引用此版本','Plans reference this version')
  case 'DEPENDENCY':return tr('有草稿或导入任务引用此标准','A draft or import job references this standard')
  case 'PERMISSION':return tr('仅有全部适用仓库权限的人员可删除','Deleting requires access to all warehouses in scope')
  case 'CATALOG_DRAFT':return tr('请在分类清单中丢弃草稿','Discard this draft in Classification lists')
  default:return ''
 }
}

function RuleBadge({rule}:{rule:{state:string;active:boolean}}){
 if(rule.state==='DRAFT')return <Badge value="DRAFT" label={systemText('草稿')}/>
 if(rule.active)return <Badge value="APPROVED" label={systemText('当前使用')}/>
 const label=rule.state==='DISABLED'?tr('已禁用','Disabled'):rule.state==='ARCHIVED'?tr('已归档','Archived'):systemText('历史版本')
 return <Badge value="VOID" label={label}/>
}

function disableReason(code?:string){
 switch(code){
  case 'LAST_DEFAULT':return tr('请先发布替代的全欧默认标准','Publish a replacement Europe-wide default first')
  case 'NO_FALLBACK':return tr('请先为受影响仓库配置上级标准','Configure a fallback for the affected warehouses first')
  case 'PERMISSION':return tr('需要全部适用仓库的管理权限','Access to all warehouses in scope is required')
  default:return ''
 }
}

function MarketCoverage({warehouses,coverage,rules}:{warehouses:any[];coverage:Record<string,string|null>;rules:any[]}){
 const byId=new Map(rules.map(rule=>[rule.id,rule]))
 const rows=warehouses.map(warehouse=>({warehouse,rule:byId.get(coverage[warehouse.code]||'')}))
 const inherited=rows.filter(({rule})=>rule?.scope==='DEFAULT'&&rule.scope_code==='EUROPE').length
 return <details className="rule-details market-coverage">
  <summary>{systemText('各市场生效标准')} <span>{tr(`${inherited}/${rows.length} 个仓库沿用全欧默认`,`${inherited}/${rows.length} warehouses use the Europe-wide default`)}</span></summary>
  <div className="table-scroll"><table><thead><tr>
   <th>{systemText('市场')}</th><th>{systemText('仓库')}</th><th>{tr('标准来源','Standard source')}</th><th>{systemText('生效标准')}</th>
  </tr></thead><tbody>{rows.map(({warehouse:w,rule})=><tr key={w.code}>
   <td><WarehouseLabel market={w.market} name={w.market_name}/></td><td>{warehouseName(w.name)}</td>
   <td>{!rule?'—':rule.scope==='WAREHOUSE'?tr('仓库专用','Warehouse override'):rule.scope==='MARKET'?tr('市场专用','Market override'):rule.scope_code==='EUROPE'?tr('全欧默认','Europe-wide default'):systemText('原默认范围')}</td>
   <td>{rule?.name||systemText('尚未配置')}</td>
  </tr>)}</tbody></table></div>
 </details>
}

export default function RuleCenter({warehouses,warehouse,notify,user,onDirty,materials=false}:{warehouses:any[];warehouse:string;notify:(s:string)=>void;user:any;onDirty:(dirty:boolean)=>void;materials?:boolean}){
 const [materialWarehouse,setMaterialWarehouse]=useState<Warehouse>()
 const [parameters,setParameters]=useState(false)
 const [v3Defaults,setV3Defaults]=useState<Record<string,string|number>>({})
 const [v2Defaults,setV2Defaults]=useState<Record<string,string|number>>({})
 const [coverage,setCoverage]=useState<Record<string,string|null>|null>(null)
 const [list,setList]=useState<any[]>([]),[labels,setLabels]=useState<Record<string,string>>({}),[selected,setSelected]=useState<any>(null),[pkg,setPkg]=useState<any>(null),[dirty,setDirty]=useState(false),[error,setError]=useState(''),[snaps,setSnaps]=useState<any[]>([]),[snapshot,setSnapshot]=useState(''),[creating,setCreating]=useState<any>(null),[publish,setPublish]=useState(false),[note,setNote]=useState(''),[overrides,setOverrides]=useState(''),[publishReason,setPublishReason]=useState('')
 const [deleting,setDeleting]=useState<any>(null),[disabling,setDisabling]=useState<any>(null)
 const [pending,setPending]=useState<'save'|'trial'|'publish'|null>(null)
 const sending=useRef(false),busy=pending!==null
 const [versionView,setVersionView]=useState('current')
 async function load(){const r=await api('/rules');const items=r.items.filter((item:{catalog_draft?:boolean;state:string})=>!(item.catalog_draft&&item.state==='DRAFT'));setList(items);setLabels(r.labels);setCoverage(r.coverage);setV2Defaults(r.v2_defaults || {});setV3Defaults(r.v3_defaults || {});return items}
 useEffect(()=>{
  if(materials&&!parameters)return
  load().catch(e=>setError(e.message));api('/snapshots').then(setSnaps).catch(e=>setError(e.message))
 },[materials,parameters])
 useEffect(()=>{onDirty(dirty||(publish&&publishReason!==note))},[dirty,publish,publishReason,note,onDirty])
 useEffect(()=>()=>onDirty(false),[onDirty])
 const availableSnaps=sortSnapshots(snaps.filter(s=>{
  if(s.warehouse==='EUROPE')return selected?.scope==='WAREHOUSE'?warehouses.some(w=>w.code===selected.scope_code&&w.region==='EUROPE'):selected?.scope==='MARKET'?warehouses.some(w=>w.market===selected.scope_code&&w.region==='EUROPE'):true
  if(selected?.scope==='WAREHOUSE')return s.warehouse===selected.scope_code
  if(selected?.scope==='MARKET')return warehouses.some(w=>w.code===s.warehouse&&w.market===selected.scope_code)
  if(selected?.scope==='DEFAULT'&&selected.scope_code==='EUROPE')return warehouses.some(w=>w.code===s.warehouse&&w.region==='EUROPE')
  return true
 }))
 useEffect(()=>{
  const trialId=selected?.proof?.snapshot_id
  setSnapshot(availableSnaps.some(s=>s.id===trialId)?trialId:availableSnaps[0]?.id||'')
 },[selected?.id,selected?.proof?.snapshot_id,snaps,warehouses])
 function backToList(){
  if(busy||(dirty&&!window.confirm(systemText('放弃未保存的规则修改？'))))return
  setDirty(false);setSelected(null);setError('')
 }
 function closePublish(){
  if(!busy&&(publishReason===note||window.confirm(systemText('放弃本次发布说明？'))))setPublish(false)
 }
 function choose(r:any){setSelected(r);setPkg(structuredClone(r.package));setNote(r.note||'');setOverrides(overrideText(r.package));setDirty(false);setError('')}
 async function action(kind:'save'|'trial'|'publish',fn:()=>Promise<any>,message:string){
  if(sending.current)return false
  sending.current=true;setPending(kind);setError('')
  try{
   const r=await fn();choose(r);setList(items=>items.map(item=>item.id===r.id?r:item))
   load().catch(e=>setError(e.message));notify(systemText(message));return true
  }catch(e:any){setError(e.message);return false}finally{sending.current=false;setPending(null)}
 }
 const draft=selected?.state==='DRAFT',publisher=canReview(user.roles)
 function disableAction(rule:any,inDetail=false){
  if(rule.state!=='PUBLISHED'||!rule.active||!publisher)return null
  const current=list.find(item=>item.id===rule.id)
  const reason=disableReason(current?.disable_blocked_reason)
  return <><button type="button" className="text-button" disabled={busy||!current?.can_disable}
   title={reason||tr('禁用标准','Disable standard')} onClick={()=>setDisabling(current)}><CirclePause size={15}/>{tr('禁用','Disable')}</button>
   {inDetail&&reason&&<span className="standard-protection">{reason}</span>}</>
 }
 const canEdit=publisher
 function deleteAction(r:any,inDetail=false){
  const permissions=inDetail?list.find(item=>item.id===r.id):r
  if(permissions?.can_delete)return <button type="button" className="text-button removal-link" disabled={busy}
    title={tr('删除标准','Delete standard')+' · '+r.name} onClick={()=>setDeleting(r)}><Trash2 size={15}/>{tr('删除标准','Delete standard')}</button>
  const reason=deletionReason(permissions?.delete_blocked_reason)
  return inDetail&&reason&&!r.active?<span className="standard-protection">{reason}</span>:null
 }
 function finishRemoval(){
  const id=deleting.id
  setDeleting(null);setError('');setList(rows=>rows.filter(r=>r.id!==id))
  if(selected?.id===id){setDirty(false);setSelected(null);setPkg(null)}
  load().catch(e=>setError(e.message));notify(tr('标准已删除','Standard deleted'))
 }
 function refreshDeletion(){
  setDeleting(null);setDisabling(null)
  load().then(items=>{
   if(selected){const item=items.find((r:{id:string})=>r.id===selected.id)
    if(item)choose(item)
    else {setDirty(false);setSelected(null);setError('')}
   }
  }).catch(e=>setError(e.message))
 }
 const published=list.filter(r=>r.state==='PUBLISHED'||(r.state==='DISABLED'&&r.published_at))
 const visibleVersions=list.filter(r=>versionView==='current'?(r.active||r.state==='DRAFT'):!r.active&&r.state!=='DRAFT')
 const localWarehouse=warehouse || (warehouses.length===1?warehouses[0].code:'')
 const defaultSource=initialSource(published,coverage||{},localWarehouse)
 function openCreator(source:any,forWarehouse?:Warehouse){
  setMaterialWarehouse(forWarehouse)
  setCreating(list.find(rule=>rule.id===source.id)||source);setError('')
  window.scrollTo({top:0,behavior:'instant'})
 }
 function savedNew(r:any){
  setCreating(null);setVersionView('current');choose(r);setList(items=>[r,...items]);load().catch(e=>setError(e.message));notify(systemText('新标准已保存为草稿'))
 }
 function saveDraft(){
  try {
   const edited=collectPackage(pkg,overrides)
   action('save',()=>api('/rules/'+selected.id,{revision:selected.revision,package:edited,note},'PATCH'),'规则草稿已保存')
  } catch(e:any){setError(e.message)}
 }
 if(creating)return <CreateRule initial={creating} sources={published} warehouses={warehouses} localWarehouse={localWarehouse} labels={labels} materialWarehouse={materialWarehouse}
   v2Defaults={v2Defaults} v3Defaults={v3Defaults} onCreated={savedNew} onClose={()=>setCreating(null)} onDirty={onDirty}/>
 if(materials&&!selected)return <>
  <div className="page-heading dms-heading">
    <h1>{systemText('物料主数据')}</h1>
    <div className="dms-segment" role="group" aria-label={systemText('物料主数据')}>
      <button aria-pressed={!parameters} onClick={()=>setParameters(false)}>{tr('DMS 物料库','DMS library')}</button>
      <button aria-pressed={parameters} onClick={()=>setParameters(true)}>{tr('仓库审核参数','Warehouse parameters')}</button>
    </div>
  </div>
  {parameters?<>{error&&<Notice message={error} tone="error"/>}
    {coverage?<MaterialStandards rules={list} coverage={coverage} warehouses={warehouses}
      create={openCreator} resume={r=>{choose(r);window.scrollTo({top:0,behavior:'instant'})}}/>:!error&&<Busy/>}
  </>:<DmsLibrary notify={notify}/>}
 </>
 return <><div className="page-heading"><div><h1>{systemText(materials?'物料主数据':'审核标准')}</h1></div>
  {!selected&&canEdit&&<button className="primary" disabled={!defaultSource} onClick={()=>openCreator(defaultSource)}><Plus size={16}/>{systemText("新建标准")}</button>}
 </div>{error&&<Notice message={error} tone="error"/>}{selected?<><div className="rule-title"><button className="back-link" disabled={busy} onClick={backToList}><ArrowLeft size={15}/>{materials?tr('返回物料主数据','Back to material master data'):systemText("返回标准列表")}</button><span className="spacer"/>{disableAction(selected,true)}{deleteAction(selected,true)}<RuleBadge rule={selected}/></div><section className="panel"><div className="panel-heading"><div><h2>{selected.name}</h2><span><RuleScopeLabel rule={selected} warehouses={warehouses}/></span></div>{!draft&&selected.state!=='ARCHIVED'&&!materials&&canEdit&&<button className="secondary" onClick={()=>openCreator(selected)}><Plus size={15}/>{systemText("基于此标准新建")}</button>}</div><div className="rule-intro">{(pkg.model==='V3'||pkg.model==='V4')?(usesOpenOrders(pkg)?systemText('未来库存＝在库数量＋未清数量＋海运计划＋空运计划。'):pkg.v3_revision?systemText("未来库存＝审核前净额＋海运计划＋空运计划。"):systemText("历史 V3 未来库存＝在库数量＋审核前净额＋海运计划。")):systemText("目标库存 X/Y 取自数据快照。下列月数用于审核判断。")}</div><RuleFields key={selected.id} showMaterials={materials} warehouse={selected.scope==='WAREHOUSE'?selected.scope_code:undefined} pkg={pkg} labels={labels} overrides={overrides} disabled={!draft||!canEdit||busy}
  onPackage={value=>{setPkg(value);setDirty(true)}} onOverrides={value=>{setOverrides(value);setDirty(true)}}/>{draft&&canEdit&&<div className="rule-edit-footer"><label>{systemText("本次修改说明")}<input disabled={busy} value={note} onChange={e=>{setNote(e.target.value);setDirty(true)}} placeholder={systemText("说明调整原因")}/></label><button className="primary" disabled={!dirty||busy} aria-busy={pending==='save'||undefined} onClick={saveDraft}><ReviewPendingLabel busy={pending==='save'} waiting={systemText('正在保存…')}><Save size={16}/>{systemText("保存草稿")}</ReviewPendingLabel></button></div>}</section>{draft&&<section className="panel trial-panel"><div className="panel-heading"><h2>{systemText("试算与发布")}</h2></div><div className="trial-controls"><SnapshotPicker label={systemText("测试数据快照")} snapshots={availableSnaps} value={snapshot} onChange={setSnapshot} disabled={busy}/><button className="secondary" disabled={!canEdit||dirty||busy||!snapshot} aria-busy={pending==='trial'||undefined} onClick={()=>action('trial',()=>api(`/rules/${selected.id}/dry-run`,{revision:selected.revision,snapshot_id:snapshot}),'规则试算已完成')}><ReviewPendingLabel busy={pending==='trial'} waiting={tr('正在试算…','Running trial…')}><FlaskConical size={16}/>{systemText("运行试算")}</ReviewPendingLabel></button>{publisher&&<button className="primary" disabled={dirty||busy||!selected.proof||selected.proof.snapshot_id!==snapshot||selected.proof.new_errors.length>0} onClick={()=>{setPublishReason(note);setPublish(true)}}><Send size={15}/>{systemText("发布此版本")}</button>}</div>{dirty&&<Notice message={systemText("请先保存草稿，再运行试算。")}/>}{!dirty&&selected.proof&&selected.proof.snapshot_id===snapshot&&<TrialImpact key={selected.id+selected.proof.at} ruleId={selected.id} proof={selected.proof}/>}</section>}{!draft&&selected.proof&&<section className="panel trial-panel"><div className="panel-heading"><h2>{systemText("发布前试算")}</h2></div><TrialImpact key={selected.id+selected.proof.at} ruleId={selected.id} proof={selected.proof}/></section>}</>:!coverage?(!error&&<Busy/>):<section className="panel">
  <div className="panel-heading"><h2>{systemText('标准与版本')}</h2>
   <select aria-label={tr('标准版本范围','Standard versions')} value={versionView} onChange={e=>setVersionView(e.target.value)}>
    <option value="current">{tr('现行与草稿','Current and draft')}</option>
    <option value="history">{tr('历史与已禁用','Historical and disabled')}</option>
   </select>
  </div>
  <MarketCoverage warehouses={warehouses} coverage={coverage} rules={list}/>
  <div className="table-scroll"><table><thead><tr><th>{systemText('审核标准')}</th><th>{systemText('适用范围')}</th><th>{systemText('状态')}</th><th>{systemText('发布时间')}</th><th/></tr></thead>
   <tbody>{visibleVersions.map(r=><tr key={r.id}><td><strong>{r.name}</strong><small>{r.note}</small></td>
    <td><RuleScopeLabel rule={r} warehouses={warehouses}/></td><td><RuleBadge rule={r}/></td><td>{date(r.published_at)}</td>
    <td><div className="standard-row-actions"><button className="text-button" onClick={()=>choose(r)}>{r.state==='DRAFT'?systemText('继续编辑'):systemText('查看标准')} →</button>{disableAction(r)}{deleteAction(r)}</div></td>
   </tr>)}{visibleVersions.length===0&&<tr><td colSpan={5}>{tr('暂无标准版本','No standard versions')}</td></tr>}</tbody></table></div>
 </section>}
 {publish&&<Modal title={systemText("发布审核标准")} closeDisabled={busy} onClose={closePublish}><div className="modal-body"><p><strong>{selected.name}</strong> · <RuleScopeLabel rule={selected} warehouses={warehouses}/></p><p>{tr(`试算 ${selected.proof.rows} 行，${selected.proof.changed} 行变化。现有计划沿用原标准。`,`Rows tested: ${selected.proof.rows}. Rows changed: ${selected.proof.changed}. Existing plans keep their original standard.`)}</p>{error&&<Notice message={error} tone="error"/>}<label>{systemText("发布说明")}<textarea rows={3} disabled={busy} value={publishReason} onChange={e=>setPublishReason(e.target.value)}/></label><div className="modal-actions"><button className="secondary" disabled={busy} onClick={closePublish}>{systemText("返回")}</button><button className="primary" disabled={!publishReason.trim()||busy} aria-busy={pending==='publish'||undefined} onClick={async()=>{const ok=await action('publish',()=>api(`/rules/${selected.id}/publish`,{revision:selected.revision,reason:publishReason}),'新审核标准已发布');if(ok)setPublish(false)}}><ReviewPendingLabel busy={pending==='publish'} waiting={systemText('正在发布…')}>{systemText("确认发布")}</ReviewPendingLabel></button></div></div></Modal>}
 {disabling&&<RemovalDialog title={tr('禁用标准','Disable standard')} confirmLabel={tr('确认禁用','Disable')} close={()=>setDisabling(null)} refresh={refreshDeletion}
   remove={async key=>{
    await api('/rules/'+encodeURIComponent(disabling.id)+'/disable',{revision:disabling.revision},'POST',key)
    setDisabling(null);setError('');notify(tr('标准已禁用','Standard disabled'))
    if(selected?.id===disabling.id){setSelected(null);setPkg(null);setDirty(false)}
    await load().catch(e=>setError(e.message))
   }}>
   <p><strong>{disabling.name}</strong> · <RuleScopeLabel rule={disabling} warehouses={warehouses}/></p>
   <p>{disabling.scope==='WAREHOUSE'?tr('新计划将优先采用市场标准，其次采用默认标准。','New plans will use the market standard, or the default if none applies.'):tr('新计划将沿用适用的默认标准。','New plans will use the applicable default standard.')}{' '}{tr('已有计划沿用原版本。','Existing plans keep their original version.')}</p>
 </RemovalDialog>}
 {deleting&&<RemovalDialog title={tr('删除标准','Delete standard')} confirmLabel={tr('确认删除','Confirm deletion')} close={()=>setDeleting(null)} refresh={refreshDeletion}
    remove={async key=>{await api('/rules/'+encodeURIComponent(deleting.id),{revision:deleting.revision},'DELETE',key);finishRemoval()}}>
   <p><strong>{deleting.name}</strong> · <RuleScopeLabel rule={deleting} warehouses={warehouses}/></p>
   <p>{usesOpenOrders(deleting.package)?tr('此标准版本及其名下的三张分类清单将一并删除。','This standard version and its associated classification lists will be deleted together.')
      :tr('此标准版本将被删除。','This standard version will be deleted.')}</p>
   {dirty&&selected?.id===deleting.id&&<p>{tr('当前页面的未保存修改也会丢弃。','Unsaved edits on this page will also be lost.')}</p>}
 </RemovalDialog>}
 </>
}
