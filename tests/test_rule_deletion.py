from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from sqlalchemy import select

from backend.catalog_store import CATALOG_COLUMNS, read_sheets, replace_sheet
from backend.db import Audit, CatalogDraft, Job, Rule, RuleCatalog, SessionLocal, User, Version
from backend.rules import default_package, upgrade_to_v3_1130
from test_api import P, clients, post


def remove(client, path, revision, key=None):
    return client.request('DELETE', P + path, json={'revision': revision},
                          headers={'Idempotency-Key': key or uuid4().hex})


def new_rule(db, name, *, active=False, state='PUBLISHED'):
    rule=Rule(id=name, name=name, scope='WAREHOUSE', scope_code='UK_MAIN', state=state,
              active=active, creator='test', package=upgrade_to_v3_1130(default_package()))
    db.add(rule)
    db.flush()
    return rule


def test_clear_and_discard_collaborative_draft(clients):
    planner, reviewer, admin, _ = clients
    with SessionLocal.begin() as db:
        source=new_rule(db,'source',active=True)
        for kind, field in [('maintenance','物料描述'), ('fluids','物料描述'), ('accessories','备件名称 英文')]:
            replace_sheet(db,source.id,kind,list(CATALOG_COLUMNS[kind]),[{field:kind}])
    draft=post(reviewer,'/catalogs/source/draft',{}).json()
    path='/catalogs/'+draft['id']
    sheet=path+'/fluids/rows'
    assert remove(planner,sheet,1).status_code==403
    assert remove(reviewer,'/catalogs/source/fluids/rows',1).status_code==409
    assert remove(admin,'/rules/'+draft['id'],1).status_code==409
    cleared=remove(reviewer,sheet,1,'clear-once')
    assert cleared.status_code==200,cleared.text
    assert cleared.json()=={'revision':2,'total':0}
    assert remove(reviewer,sheet,1,'clear-once').json()==cleared.json()
    assert remove(admin,path+'/draft',1).status_code==409
    with SessionLocal() as db:
        assert read_sheets(db,'source')['fluids']==[{'物料描述':'fluids'}]
        rows=read_sheets(db,draft['id'])
        assert not rows['fluids'] and rows['accessories'] and rows['maintenance']
        assert db.get(RuleCatalog,(draft['id'],'fluids')).columns==list(CATALOG_COLUMNS['fluids'])
    deleted=remove(admin,path+'/draft',2,'discard-once')
    assert deleted.status_code==200,deleted.text
    assert deleted.json()['source_id']=='source'
    assert remove(admin,path+'/draft',2,'discard-once').json()==deleted.json()
    new=post(reviewer,'/catalogs/source/draft',{}).json()
    assert new['id']!=draft['id']
    assert remove(admin,path+'/draft',2,'discard-once').json()==deleted.json()
    with SessionLocal() as db:
        assert not db.get(Rule,draft['id'])
        assert not db.get(RuleCatalog,(draft['id'],'fluids'))
        assert db.get(CatalogDraft,'source').draft_id==new['id']
        assert read_sheets(db,new['id'])==read_sheets(db,'source')
        assert len(db.scalars(select(Audit).where(Audit.action=='丢弃分类清单草稿')).all())==1
    next_path='/catalogs/'+new['id']
    cleared=remove(admin,next_path+'/fluids/rows',new['revision']).json()
    preview=post(admin,next_path+'/impact',{'revision':cleared['revision']}).json()
    assert preview['can_publish'] and not preview['missing_sheets']
    assert {k:v['removed'] for k,v in preview['sheets'].items()}=={'maintenance':0,'fluids':1,'accessories':0}
    published=post(admin,next_path+'/publish',{'revision':cleared['revision'],'preview_token':preview['preview_token']})
    assert published.status_code==200,published.text
    with SessionLocal() as db:
        assert db.get(Rule,new['id']).active and not db.get(Rule,'source').active
        assert not read_sheets(db,new['id'])['fluids'] and read_sheets(db,'source')['fluids']


def test_history_references_visibility_and_expired_draft_cleanup(clients):
    planner, reviewer, admin, _ = clients
    with SessionLocal.begin() as db:
        base=new_rule(db,'base',active=True)
        retired=new_rule(db,'unused')
        replace_sheet(db,retired.id,'maintenance',['物料描述'],[{'物料描述':'legacy'}])
        pinned=new_rule(db,'pinned')
        version=db.scalars(select(Version)).first()
        version.rule_id=pinned.id
        former=new_rule(db,'formerly-used')
        db.add(Audit(user_id='test',action='切换计算依据',version_id=version.id,
                     detail={'old_rule':former.id,'new_rule':pinned.id}))
        pending=new_rule(db,'import-test')
        uid=db.scalar(select(User.id).where(User.username=='test_reviewer'))
        db.add(Job(id='checking',kind='import',state='RUNNING',warehouse='UK_MAIN',
                   user_id=uid,payload={'validation_rule_id':pending.id}))
        regular=new_rule(db,'ordinary',state='DRAFT')
        trial=new_rule(db,'trial-source')
        regular.proof={'baseline_rule_id':trial.id}

    def listed():
        return {r['id']:r for r in admin.get(P+'/rules').json()['items']}

    records=listed()
    for ident, reason in [('base','ACTIVE'),('pinned','REFERENCED'),('formerly-used','REFERENCED'),
                          ('import-test','DEPENDENCY'),('trial-source','DEPENDENCY')]:
        assert records[ident]['delete_blocked_reason']==reason and not records[ident]['can_delete']
        assert remove(admin,'/rules/'+ident,records[ident]['revision']).status_code==409
    assert remove(admin,'/rules/ordinary',0).status_code==409
    assert remove(admin,'/rules/ordinary',records['ordinary']['revision']).status_code==200
    assert listed()['trial-source']['can_delete']
    assert records['unused']['can_delete']
    assert remove(planner,'/rules/unused',1).status_code==403
    with SessionLocal.begin() as db:
        account=db.scalar(select(User).where(User.username=='test_reviewer'))
        account.warehouses=['ES_NSC']
    assert remove(reviewer,'/rules/unused',1).status_code==403
    # A historical version without plan references can be deleted together with its own sheets.
    assert remove(admin,'/rules/unused',1,'unused-once').status_code==200
    assert remove(admin,'/rules/unused',1,'unused-once').status_code==200
    draft=post(admin,'/catalogs/base/draft',{}).json()
    with SessionLocal.begin() as db:
        assert not db.get(RuleCatalog,('unused','maintenance'))
        db.get(Rule,'base').active=False
    assert listed()['base']['delete_blocked_reason']=='DEPENDENCY'
    assert remove(admin,'/catalogs/'+draft['id']+'/draft',draft['revision']).status_code==200
    assert listed()['base']['can_delete']


def test_concurrent_delete_retries_share_receipt(clients):
    _, reviewer, _, _=clients
    with SessionLocal.begin() as db:
        new_rule(db,'double-click',state='DRAFT')
    start=Barrier(2)
    def run(_):
        start.wait(timeout=10)
        return remove(reviewer,'/rules/double-click',1,'double-click-once')
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(run,range(2)))
    assert [r.status_code for r in responses]==[200,200]
    assert responses[0].json()==responses[1].json()
    with SessionLocal() as db:
        assert not db.get(Rule,'double-click')
        assert len(db.scalars(select(Audit).where(Audit.action=='删除审核标准')).all())==1
