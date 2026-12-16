import {systemText, tr} from './i18n'
import WarehouseLabel from './WarehouseLabel'
import type {Rule, Warehouse} from './RuleForm'
import './material-standards.css'

type Props={
  rules:Rule[]; warehouses:Warehouse[]; coverage:Record<string,string|null>
  create:(source:Rule,warehouse:Warehouse)=>void; resume:(draft:Rule)=>void
}

function supportsMaterials(rule:Rule){
  return rule.package.model==='V3'||rule.package.model==='V4'
}

function materialCount(rule:Rule){
  const count=Object.keys(rule.package.master_data?.items||{}).length
  return tr(`${count} 项`,count===1?'1 material':`${count} materials`)
}

export default function MaterialStandards({rules,warehouses,coverage,create,resume}:Props){
  const active=new Map(rules.filter(r=>r.active&&r.state==='PUBLISHED').map(r=>[r.id,r]))
  const drafts=rules.filter(r=>r.state==='DRAFT'&&r.scope==='WAREHOUSE'&&r.can_edit_scope&&supportsMaterials(r))
  return <section className="panel material-standards">
    <div className="panel-heading"><h2>{tr('仓库审核参数','Warehouse parameters')}</h2>
      <span>{tr('草稿试算并发布后生效，已有计划沿用原版。','Run a trial and publish the draft to apply changes. Existing plans keep their version.')}</span>
    </div>
    {!warehouses.length?<p className="rule-intro">{tr('尚未分配仓库','No warehouse assigned yet')}</p>:
      <ul>{warehouses.map(w=>{
        // Use the effective rule for this warehouse only. Never fall back to another warehouse.
        const source=active.get(coverage[w.code]||'')
        const localDrafts=drafts.filter(r=>r.scope_code===w.code)
        return <li key={w.code}>
          <div className="material-row">
            <strong><WarehouseLabel code={w.code} name={w.name}/></strong>
            <div className="material-source">{source?.name||systemText('尚未配置')}</div>
            {source&&supportsMaterials(source)?<>
              <span>{materialCount(source)}</span>
              <button type="button" className="secondary compact" onClick={()=>create(source,w)}>
                {localDrafts.length?tr('另建草稿','New draft'):tr('维护参数','Edit parameters')}
              </button>
            </>:<span className="material-unavailable">{tr('需先配置 V3 或 V4 标准','Set up a V3 or V4 standard first')}</span>}
          </div>
          {localDrafts.map(draft=><div className="material-row material-draft" key={draft.id}>
            <span>{systemText('草稿')}</span><div className="material-source">{draft.name}</div>
            <span>{materialCount(draft)}</span>
            <button type="button" className="text-button" onClick={()=>resume(draft)}>{systemText('继续编辑')}</button>
          </div>)}
        </li>
      })}</ul>}
    <p className="rule-intro">{tr('补录包装体积请在计划旁点「概览 → 缺包装体积」，需有全部欧洲仓库权限。','To add missing packed volumes, open Overview → Missing packed volume beside a plan. Access to all European warehouses is required.')}</p>
  </section>
}
