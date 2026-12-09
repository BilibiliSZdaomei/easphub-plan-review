from copy import deepcopy

from sqlalchemy import select

from backend.db import SessionLocal, Snapshot, User, Rule
from backend.jobs import run_job
from test_api import P, post, clients


def ok(response):
    assert response.status_code==200,response.text[:300]
    return response.json()


def test_pan_european_import_is_visible_and_market_rules_keep_priority(clients):
    uk,reviewer,_,spain=clients
    caps=ok(reviewer.get(P+'/snapshot-scopes'))
    assert caps=={'europe':True,'can_publish_europe':True}
    data={'warehouse':'EUROPE','kind':'standard'}
    content='物料号,物料名称,审核前净额,海运计划,空运计划\nEU-TEST,测试备件,8,1,0\n'.encode('utf-8-sig')
    files={'file':('shared.csv',content)}
    assert uk.post(P+'/imports',files=files,data=data).status_code==403
    assert reviewer.post(P+'/imports',files=files,data={'warehouse':'EUROPE','kind':'plan'}).status_code==403
    job=ok(reviewer.post(P+'/imports',files=files,data=data))
    run_job(job['id'])
    request={'name':'全欧验证','as_of':'2026-12-01','basis':'公开给欧洲各仓的合成数据'}
    snap=ok(post(reviewer,'/imports/'+job['id']+'/commit',request))['snapshot_id']
    for subject,code in ((uk,'UK_MAIN'),(spain,'ES_NSC')):
        available=ok(subject.get(P+'/snapshots',params={'warehouse':code}))
        assert available[0]['warehouse']==code and available[-1]['id']==snap
        assert ok(subject.get(P+'/snapshots/'+snap+'/materials'))[0]['material_code']=='EU-TEST'
    with SessionLocal.begin() as db:
        rule=db.scalar(select(Rule).where(Rule.scope=='DEFAULT',Rule.active.is_(True)))
        local=Rule(name='英国专用验证',scope='MARKET',scope_code='UK',active=True,state='PUBLISHED',package=deepcopy(rule.package),creator='qa')
        db.add(local);db.flush();local_id=local.id
        assert db.get(Snapshot,snap).warehouse is None
        person=db.scalar(select(User).where(User.username=='test_reviewer'));person.warehouses=['UK_MAIN']
    assert not ok(reviewer.get(P+'/snapshot-scopes'))['can_publish_europe']
    assert reviewer.post(P+'/imports',files=files,data=data).status_code==403
    new=ok(post(uk,'/batches',{'warehouse':'UK_MAIN','period':'2026-12','title':'英国沿用本市场规则','snapshot_id':snap,'use_snapshot_plan':True}))
    version=ok(uk.get(P+'/versions/'+new['current_id']))
    assert version['rule']['id']==local_id and version['snapshot']['id']==snap
    assert [r['input']['material_code'] for r in version['items']]==['EU-TEST']
    assert not any(w['code']=='EUROPE' for w in ok(uk.get(P+'/warehouses')))
    with SessionLocal.begin() as db:
        person=db.scalar(select(User).where(User.username=='spain'));person.warehouses=[]
    assert spain.get(P+'/snapshots/'+snap+'/materials').status_code==403
    assert ok(spain.get(P+'/snapshots'))==[]

