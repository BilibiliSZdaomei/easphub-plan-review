from copy import deepcopy

from sqlalchemy import select

from backend.db import Audit, Rule, SessionLocal, User, Version, Warehouse
from backend.markets import EUROPE
from backend.services import active_rule
from test_api import P, clients, current, post


def test_disable_inherits_by_scope_keeps_pinned_plan_and_copy_uses_default(clients):
    planner, reviewer, admin, _ = clients
    batch, version = current(planner)
    with SessionLocal.begin() as db:
        default = active_rule(db,'UK_MAIN')
        default_id = default.id
        market = db.get(Warehouse,'UK_MAIN').market
        for ident,kind,code in [('special-market','MARKET',market),('special-warehouse','WAREHOUSE','UK_MAIN')]:
            db.add(Rule(id=ident,name=ident,scope=kind,scope_code=code,state='PUBLISHED',
                        active=True,creator='fixture',package=deepcopy(default.package)))
        db.flush()
        db.get(Version,version['id']).rule_id='special-warehouse'

    def listing():
        response=admin.get(P+'/rules').json()
        return response['coverage'],{r['id']:r for r in response['items']}

    coverage, rules=listing()
    assert coverage['UK_MAIN']=='special-warehouse'
    assert rules['special-warehouse']['can_disable'] and rules['special-market']['can_disable']
    assert rules[default_id]['disable_blocked_reason']=='LAST_DEFAULT'
    assert post(admin,'/rules/'+default_id+'/disable',{'revision':rules[default_id]['revision']}).status_code==409
    path='/rules/special-warehouse/disable'
    assert post(planner,path,{'revision':1}).status_code==403
    assert post(reviewer,path,{'revision':0}).status_code==409
    result=post(reviewer,path,{'revision':1},'disable-local')
    assert result.status_code==200,result.text
    assert result.json()['state']=='DISABLED' and not result.json()['active']
    assert post(reviewer,path,{'revision':1},'disable-local').json()==result.json()
    coverage, rules=listing()
    assert coverage['UK_MAIN']=='special-market'
    assert rules['special-warehouse']['disable_blocked_reason']=='NOT_ACTIVE'
    assert post(reviewer,'/rules/special-market/disable',{'revision':1}).status_code==200
    coverage, rules=listing()
    assert coverage['UK_MAIN']==default_id
    assert rules['special-warehouse']['delete_blocked_reason']=='REFERENCED'
    copy=post(planner,'/batches/'+batch['id']+'/copy',{'version_id':version['id']})
    assert copy.status_code==200,copy.text
    created=post(planner,'/batches',{'warehouse':'UK_MAIN','period':'2026-12','title':'继承全欧'})
    assert created.status_code==200,created.text
    pinned_path='/versions/'+version['id']
    revision=planner.get(P+pinned_path).json()['revision']
    assert planner.post(P+pinned_path+'/snapshot-preview',json={'revision':revision,'rule_id':'special-warehouse'}).status_code==200
    new_path='/versions/'+created.json()['current_id']
    assert planner.post(P+new_path+'/snapshot-preview',json={'revision':created.json()['revision'],'rule_id':'special-warehouse'}).status_code==422
    assert post(planner,pinned_path+'/submit',{'revision':revision}).status_code==200
    with SessionLocal() as db:
        assert db.get(Version,version['id']).rule_id=='special-warehouse'
        assert all(db.get(Version,response.json()['current_id']).rule_id==default_id for response in (created,copy))
        assert len(db.scalars(select(Audit).where(Audit.action=='禁用审核标准')).all())==2


def test_disable_requires_whole_scope_and_invalidates_open_catalog_draft(clients):
    _,reviewer,admin,_=clients
    from backend.rules import upgrade_to_v3_1130
    with SessionLocal.begin() as db:
        default=active_rule(db,'UK_MAIN')
        market=db.get(Warehouse,'UK_MAIN').market
        db.add(Warehouse(code='SECOND_UK',market=market,name='另一英国仓'))
        admin_user=db.scalar(select(User).where(User.username=='test_steward'))
        admin_user.warehouses=[*admin_user.warehouses,'SECOND_UK']
        db.add(Rule(id='both-uk',name='两仓通用',scope='MARKET',scope_code=market,state='PUBLISHED',
                    active=True,creator='fixture',package=upgrade_to_v3_1130(default.package)))
        assert default.scope_code==EUROPE
    visible={r['id']:r for r in reviewer.get(P+'/rules').json()['items']}
    assert visible['both-uk']['disable_blocked_reason']=='PERMISSION'
    assert post(reviewer,'/rules/both-uk/disable',{'revision':1}).status_code==403
    draft=post(admin,'/catalogs/both-uk/draft',{})
    assert draft.status_code==200,draft.text
    assert post(admin,'/rules/both-uk/disable',{'revision':1}).status_code==200
    assert post(admin,'/catalogs/'+draft.json()['id']+'/impact',{'revision':draft.json()['revision']}).status_code==409
    assert post(admin,'/catalogs/both-uk/draft',{}).status_code==409
