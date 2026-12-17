from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from backend.db import Audit, Batch, PartVolume, RuleCatalog, SessionLocal, Version
from backend.part_volumes import material_key
from test_api import P, claim, clients, current, post, ready
from test_split_review import ok


def report(client, role='planner', scope='me', **params):
    return ok(client.get(P+'/work-records',params=dict(role=role,scope=scope,**params)))


def test_split_handoff_undo_notes_and_resubmission(clients):
    planner,first,second,outsider=clients
    batch,draft=ready(planner)
    base='/versions/'+draft['id']
    ids=[r['id'] for r in draft['items']]
    regular=next(r['id'] for r in draft['items'] if r['approval_status']=='APPROVED')
    exceptional=next(r['id'] for r in draft['items'] if r['approval_status']=='EXCEPTION_APPROVED')
    other=[i for i in ids if i not in (regular,exceptional)]
    n=len(ids)
    ok(post(planner,base+'/submit',{'revision':draft['revision']}))
    open_counts=report(planner)['counts']
    assert (open_counts['plans'],open_counts['first'],open_counts['awaiting'],open_counts['first_closed'])==(1,n,n,0)
    assert report(second,'reviewer','team')['counts']['pending']==n
    assert report(first,'reviewer')['counts']['review']==0
    rev=claim(first,base)['revision']
    assert report(first,'reviewer')['counts']['pending']==n
    def act(who,operation,**body):
        nonlocal rev
        response=ok(post(who,base+'/'+operation,dict(revision=rev,**body)))
        rev=response.get('revision',rev)
        return response
    act(first,'reviews',ids=[regular,exceptional],decision='APPROVED',reason='按船期')
    before=report(first,'reviewer',metric='note')
    assert before['first_round']['total']==dict(released=0,not_released=0,pending=2,unknown=0,exceptions=0)
    assert (before['counts']['review'],before['counts']['regular'],before['counts']['exception'],before['counts']['notes'],before['counts']['annotated'])==(2,1,1,1,2)
    assert {f['note'] for f in before['detail']['rows']}=={'按船期'}
    assert report(first,'reviewer',sku='DEMO-')['detail']['total']==0
    exact_code=before['detail']['rows'][0]['code']
    assert report(first,'reviewer',sku=exact_code.lower())['detail']['total']==1
    act(first,'undo')
    assert report(first,'reviewer')['counts']['review']==0
    assert report(first,'reviewer')['counts']['notes']==0
    act(first,'redo')
    recipient=ok(second.get(P+'/me'))['user']['id']
    act(first,'transfer',reviewer_id=recipient)
    mine=report(first,'reviewer')
    assert (mine['counts']['pending'],mine['counts']['transfers'])==(0,1)
    assert (mine['transfers'][0]['reviewed'],mine['transfers'][0]['pending'])==(2,n-2)
    act(second,'reviews',ids=[regular],decision='REJECTED',reason='重新核实')
    act(second,'reviews',ids=[regular],decision='APPROVED')
    act(second,'reviews',ids=other,decision='REJECTED',reason='库存充足')
    team=report(second,'reviewer','team')
    assert team['counts']['plans']==1 and team['counts']['review']==n
    assert sorted(m['lines'] for m in team['members'])==sorted((2,n-1))
    assert report(second,'reviewer')['counts']['review']==n-1
    assert team['counts']['notes']==3 and team['counts']['rejected']==n-2
    assert team['counts']['released']==0 and report(planner)['counts']['first_released']==0
    change=act(second,'return',mode='release_approved')
    metrics=report(planner)['counts']
    assert (metrics['first_closed'],metrics['first_released'],metrics['first_exception'],metrics['fix'],metrics['released'])==(n,2,1,n-2,2)
    assert metrics['first_not_released']==n-2
    chart=report(second,'reviewer','team')['first_round']
    expected=dict(released=2,not_released=n-2,pending=0,unknown=0,exceptions=1)
    returned=report(second,'combined','team',person=recipient,metric='returned')
    assert returned['detail']['total']==n-2 and returned['counts']['fix']==0
    assert chart['total']==report(planner)['first_round']['total']==expected
    plan,=chart['plans']
    assert plan['batch']==batch['id'] and {k:plan[k] for k in expected}==expected
    assert report(first,'reviewer')['first_round']['total']==dict(released=2,not_released=0,pending=0,unknown=0,exceptions=1)
    assert report(second,'reviewer')['first_round']['total']==dict(released=1,not_released=n-2,pending=0,unknown=0,exceptions=0)
    assert report(outsider)['first_round']['plans']==[]
    first_declines=report(planner,metric='first_not_released')['detail']
    assert first_declines['total']==n-2 and {row['status'] for row in first_declines['rows']}=={'NOT_RELEASED'}
    declines=report(planner,metric='returned')
    assert declines['detail']['total']==n-2 and all(r['note']=='库存充足' for r in declines['detail']['rows'])
    assert {r['actor'] for r in declines['detail']['rows']}=={ok(second.get(P+'/me'))['user']['name']}
    assert report(first,'reviewer')['counts']['released']==1 and report(second,'reviewer')['counts']['released']==1
    assert report(outsider,metric='returned')['detail']['total']==0
    nxt='/versions/'+change['version_id']
    ok(post(planner,nxt+'/submit',{'revision':ok(planner.get(P+nxt))['revision']}))
    again=report(planner)['counts']
    assert (again['plans'],again['first'],again['first_released'],again['resubmitted'],again['fix'])==(1,n,2,n-2,0)
    assert report(planner,metric='submitted')['detail']['total']==2*n-2


def test_first_round_entirely_exception_approved_counts_when_released(clients):
    planner,reviewer,admin,_=clients
    _,draft=ready(planner)
    base='/versions/'+draft['id']
    exceptional={r['id'] for r in draft['items'] if r['approval_status']=='EXCEPTION_APPROVED'}
    assert exceptional
    with SessionLocal.begin() as db:
        version=db.get(Version,draft['id'])
        version.items=[r for r in version.items if r['id'] in exceptional]
    revision=ok(planner.get(P+base))['revision']
    ok(post(planner,base+'/submit',{'revision':revision}))
    claimed=claim(reviewer,base)
    signed=ok(post(reviewer,base+'/reviews',{'revision':claimed['revision'],'ids':list(exceptional),'decision':'APPROVED'}))
    assert signed['exception_count']==len(exceptional)
    pending=report(planner,metric='first_released')
    assert pending['counts']['first_closed']==pending['detail']['total']==0
    ok(post(reviewer,base+'/finalize',{'revision':signed['revision'],'outcome':'APPROVED'}))
    for client,scope in ((planner,'me'),(admin,'team')):
        released=report(client,scope=scope,metric='first_released')
        counts=released['counts']
        assert counts['first_closed']==counts['first_released']==counts['first_exception']==len(exceptional)
        assert released['detail']['total']==len(exceptional)
        assert {r['status'] for r in released['detail']['rows']}=={'EXCEPTION_APPROVED'}


def test_dates_dimensions_historic_volumes_and_permissions(clients, monkeypatch):
    monkeypatch.setenv("PLAN_REVIEW_VOLUME_SOURCE", "legacy")
    planner,reviewer,admin,foreign=clients
    b,v=current(planner);base='/versions/'+v['id']
    today=datetime.now(timezone.utc).date()
    with SessionLocal.begin() as db:
        batch=db.get(Batch,b['id'])
        batch.period='2024-02'
        version=db.get(Version,v['id'])
        row=deepcopy(version.items[0]);code=row['input']['material_code']
        row['input'].update(local_abc='N1',material_abc='N',sea_plan_qty='3',air_plan_qty='2')
        version.items=[row]
        db.add_all([PartVolume(material_key=material_key(code),effective_on=today-timedelta(days=1),unit_cm3='25000',source='manual'),
                    PartVolume(material_key=material_key(code),effective_on=today+timedelta(days=1),unit_cm3='70000',source='manual')])
        catalog=db.get(RuleCatalog,(version.rule_id,'fluids'))
        entries=[{'id':'fluid','values':{'SKU':code,'物料描述':'制动液'}}]
        if catalog:catalog.rows=entries
        else:db.add(RuleCatalog(rule_id=version.rule_id,kind='fluids',columns=['SKU','物料描述'],rows=entries))
    ok(post(planner,base+'/submit',{'revision':ok(planner.get(P+base))['revision']}))
    r=report(planner,tag='fluids',market='UK',local='N1',material='N')
    assert r['detail']['total']==1 and r['distribution']['local']=={'N1':1} and r['distribution']['material']=={'N':1}
    volume=r['volume']['first']
    assert (Decimal(volume['sea']),Decimal(volume['air']),Decimal(volume['total']))==(Decimal('.075'),Decimal('.050'),Decimal('.125'))
    assert (volume['rows'],volume['matched'],volume['partial'])==(1,1,False)
    dates=dict(start='2024-02-01',end='2024-02-29',interval='quarter')
    assert report(planner,**dates)['counts']['first']==0
    assert report(planner,clock='plan',**dates)['trend']=={'2024-Q1':{'lines':1}}
    assert report(planner,interval='day')['trend']=={today.isoformat():{'lines':1}}
    assert report(planner,clock='plan',**{**dates,'interval':'day'})['trend']=={'2024-02-01':{'lines':1}}
    assert report(planner,tag='no_stock')['detail']['total']==0
    assert report(foreign,market='UK')['counts']['plans']==0
    assert report(planner,metric='missing',volume_stage='released')['detail']['total']==0
    assert planner.get(P+'/work-records',params={'metric':'missing','volume_stage':'review'}).status_code==422
    for client in (planner,reviewer):
        assert client.get(P+'/work-records?scope=team').status_code==403
    assert planner.get(P+'/work-records?role=reviewer').status_code==403
    assert planner.get(P+'/work-records?person='+ok(reviewer.get(P+'/me'))['user']['id']).status_code==403
    assert not r['options']['people'] and not r['can_fill']
    assert report(admin,scope='team',market='UK')['counts']['plans']==1


def test_new_material_after_return_is_a_first_submission_even_with_a_date_filter(clients):
    planner,reviewer,_,_=clients
    batch,v=ready(planner);base='/versions/'+v['id'];n=len(v['items'])
    ok(post(planner,base+'/submit',{'revision':v['revision']}))
    claimed=claim(reviewer,base)
    change=ok(post(reviewer,base+'/return',{'revision':claimed['revision']}))
    with SessionLocal.begin() as db:
        old=db.get(Version,v['id']);old.created_at=old.submitted_at='2023-03-01T10:00:00+00:00'
        # A genuinely new SKU and a reimported old SKU can both get new row IDs.
        nxt=db.get(Version,change['version_id'])
        original=deepcopy(nxt.items)
        added=deepcopy(original[0])
        added['id']='new-row-id';added['input']['material_code']='NEW-001'
        original[0]['id']='reimported-id'
        nxt.items=[*original,added]
    base='/versions/'+change['version_id']
    ok(post(planner,base+'/submit',{'revision':ok(planner.get(P+base))['revision']}))
    now=report(planner,metric='first')
    assert (now['counts']['first'],now['counts']['resubmitted'],now['counts']['awaiting'])==(1,n,1)
    assert [r['code'] for r in now['detail']['rows']]==['NEW-001']
    assert now['first_round']['total']['pending']==1
    signed=claim(reviewer,base)
    ok(post(reviewer,base+'/reviews',{'revision':signed['revision'],'ids':[r['id'] for r in signed['items']],'decision':'APPROVED'}))
    assert report(reviewer,'reviewer')['first_round']['total']['pending']==1
    all_history=report(planner,start='2023-03-01')
    assert (all_history['counts']['first'],all_history['counts']['resubmitted'],all_history['counts']['plans'])==(n+1,n,1)


def test_full_return_and_unknown_legacy_signer(clients):
    planner,reviewer,admin,_=clients
    _,v=ready(planner);base='/versions/'+v['id']
    ok(post(planner,base+'/submit',{'revision':v['revision']}))
    claimed=claim(reviewer,base)
    signed=ok(post(reviewer,base+'/reviews',{'revision':claimed['revision'],'ids':[v['items'][0]['id']],'decision':'APPROVED','reason':'缺少旧逐行日志'}))
    ok(post(reviewer,base+'/return',{'revision':signed['revision'],'reason':'请核对'}))
    counts=report(planner)['counts']
    assert counts['first_closed']==len(v['items']) and counts['released']==counts['first_released']==0
    with SessionLocal.begin() as db:
        version=db.get(Version,v['id'])
        for event in db.scalars(select(Audit).where(Audit.version_id==version.id,Audit.action=='保存行复审')):
            event.action='旧版摘要'
        items=deepcopy(version.items)
        items[0]['decision'].pop('reviewer_id')
        items[0]['decision'].pop('reviewer_name',None)
        version.items=items
    hist=report(admin,'reviewer','team')
    assert hist['counts']['legacy']==1 and hist['counts']['notes']==0 and hist['counts']['annotated']==1
    assert hist['detail']['rows'][0]['actor']==''
    assert report(reviewer,'reviewer')['counts']['review']==0

def test_admin_views_combine_work_by_market_or_person_without_counting_lines_twice(clients):
    from backend import services
    from backend.db import User

    planner, reviewer, admin, idle = clients
    ids = [ok(c.get(P+'/me'))['user']['id'] for c in clients]
    batch, draft = ready(planner)
    n = len(draft['items'])
    base = '/versions/'+draft['id']
    ok(post(planner,base+'/submit',{'revision':draft['revision']}))
    claimed = claim(reviewer,base)
    signed = ok(post(reviewer,base+'/reviews',{'revision':claimed['revision'],
                     'ids':[row['id'] for row in claimed['items']], 'decision':'APPROVED'}))
    ok(post(reviewer,base+'/finalize',{'revision':signed['revision']}))

    with SessionLocal.begin() as db:
        owner = db.get(User,ids[1])
        new = services.new_batch(db,owner,dict(warehouse='ES_NSC',title='另一市场',period=batch['period']),
                                 source_rows=[{'input':dict(draft['items'][0]['input'],reference_origin='plan_file')}])
        services.submit(db,owner,new.current_id,{'revision':db.get(Version,new.current_id).revision})

    all_work = report(admin,'combined','team')
    assert all_work['counts']['submitted_plans']==2 and all_work['counts']['reviewed_plans']==1
    assert all_work['counts']['involved']==all_work['counts']['first']==all_work['detail']['total']==n+1
    assert all_work['counts']['review']==all_work['counts']['released']==n
    assert all_work['counts']['pending']==1
    assert sum(all_work['distribution']['local'].values())==n+1
    assert sum(p['released'] for p in all_work['first_round']['plans'])==n
    assert all_work['first_round']['total']['pending']==1
    uk = report(admin,'combined','team',market='UK')
    es = report(admin,'combined','team',market='ES')
    assert uk['detail']['total']==uk['first_round']['total']['released']==n
    assert es['detail']['total']==es['counts']['pending']==1 and es['counts']['released']==0
    mixed = report(admin,'combined','team',person=ids[1])
    assert (mixed['counts']['first'],mixed['counts']['review'],mixed['counts']['released'])==(1,n,n)
    assert mixed['detail']['total']==n+1 and mixed['volume']['review']['rows']==n
    assert report(admin,'combined','team',person=ids[0])['counts']['review']==0
    assert report(admin,'combined','team',person=ids[3])['counts']['plans']==0
    assert ids[3] in {p['id'] for p in ok(admin.get(P+'/work-records/people'))}
    assert admin.get(P+'/work-records',params=dict(role='combined',scope='team',market='ES',person=ids[1])).status_code==422
    assert reviewer.get(P+'/work-records/people').status_code==403
    assert planner.get(P+'/work-records',params=dict(scope='me',role='combined')).status_code==403
    with SessionLocal.begin() as db:
        db.get(User,ids[2]).warehouses=['ES_NSC']
    limited = report(admin,'combined','team')
    assert limited['detail']['total']==1 and limited['counts']['review']==0
    assert ids[0] not in {p['id'] for p in ok(admin.get(P+'/work-records/people'))}
    assert report(admin,'combined','team',person=ids[0])['detail']['total']==0


def test_first_round_chart_groups_entire_plans_independently_of_the_detail_page(clients):
    from backend import services
    from backend.db import User
    planner, reviewer, *_ = clients
    batch, draft = ready(planner)
    # Intentionally identical titles and overlapping material codes across plans.
    with SessionLocal.begin() as db:
        owner = db.get(User,ok(planner.get(P+'/me'))['user']['id'])
        sample = draft['items'][0]['input']
        batches = [batch['id']]
        for size in (1, 39):
            lines = [{'input':dict(sample,material_code=f'SKU-{i}',reference_origin='plan_file')} for i in range(size)]
            new = services.new_batch(db,owner,dict(warehouse='UK_MAIN',title=batch['title'],period=batch['period']),source_rows=lines)
            services.submit(db,owner,new.current_id,{'revision':db.get(Version,new.current_id).revision})
            batches.append(new.id)
    base = '/versions/'+draft['id']
    ok(post(planner,base+'/submit',{'revision':draft['revision']}))
    claimed=claim(reviewer,base)
    ok(post(reviewer,base+'/return',{'revision':claimed['revision']}))
    single='/versions/'+ok(planner.get(P+'/batches/'+batches[1]))['current_id']
    claimed=claim(reviewer,single)
    signed=ok(post(reviewer,single+'/reviews',{'revision':claimed['revision'],'ids':[claimed['items'][0]['id']],'decision':'APPROVED'}))
    ok(post(reviewer,single+'/finalize',{'revision':signed['revision']}))
    snap=report(planner,include_detail=False)
    chart=snap['first_round']
    plans={p['batch']:p for p in chart['plans']}
    assert set(plans)==set(batches) and len({p['number'] for p in plans.values()})==3
    assert all(p['title']==batch['title'] for p in plans.values())
    assert (plans[batches[0]]['not_released'], plans[batches[1]]['released'], plans[batches[2]]['pending'])==(len(draft['items']),1,39)
    assert chart['total']['released']==1 and chart['total']['not_released']==len(draft['items'])
    assert chart['total']['pending']==39 and snap['detail']['rows']==[]
    assert report(planner,metric='submitted',page=2,q='SKU-')['first_round']==chart
