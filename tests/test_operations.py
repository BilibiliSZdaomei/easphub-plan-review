"""Operational regression cases. All data lives in the isolated API fixture."""
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import select
from backend import jobs
from backend.db import Audit, Job, SessionLocal, User
from test_api import clients, P, post
from test_dms import publish
from test_order_execution import order, split
from test_planner_reference import ok
from test_quantity_rounds import table, submit
from test_v4_1217 import create_v4_draft, example_book, import_file
from test_export_layout import export_bytes


def test_air_indicator_and_export_do_not_require_extra_review_steps(clients):
    p,r=clients[:2]
    publish(r,('dms.csv','物料编码,DMS备件名称,不可运输方式\nTEST-6,测试六,AIR\n'.encode('utf-8-sig')))
    _,b,path=create_v4_draft(p)
    import_file(p,path,example_book())
    signed=submit(p,r,path)
    rows=table(r,path)
    assert rows['TEST-2']['table_values']['air_allowed']=='否'
    assert rows['TEST-5']['table_values']['air_allowed']=='无数据'
    assert rows['TEST-6']['table_values']['air_allowed']=='否'
    selected=[rows[c]['id'] for c in ('TEST-2','TEST-5')]
    stage=ok(post(r,path+'/reviews',dict(revision=signed['revision'],ids=selected,
                                        only_pending=True,decision='APPROVED')))
    ok(post(r,path+'/finalize',dict(revision=stage['revision'])))
    assert len(ok(p.get(P+'/batches/'+b['id']+'/orders'))['rows'])==5
    book=load_workbook(BytesIO(export_bytes(p,b['current_id'])),read_only=True,data_only=False)
    assert 'EXACT(' in book.active['AD6'].value and '"否"' in book.active['AD6'].value
    book.close()


def test_repeat_partial_orders_keep_normal_quantity_and_revision_limits(clients):
    p,r=clients[:2]
    url,vid,_=split(p,r)
    url+='/orders'
    row=ok(p.get(P+url))['rows'][0]
    entry=order(vid,0,[dict(id=row['id'],sea='1',air='0')])
    ok(post(p,url,entry))
    assert post(p,url,entry).status_code==409
    repeat=ok(post(p,url,dict(entry,revision=1)))
    def remaining():
        return next(t['left_sea'] for t in ok(p.get(P+url))['rows'] if t['id']==row['id'])
    assert int(remaining())==int(row['sea'])-2
    excess=order(vid,2,[dict(id=row['id'],sea=row['sea'],air='0')])
    assert post(p,url,excess).status_code==409
    ok(post(p,url,dict(kind='undo',version_id=vid,revision=2,record_id=repeat['id'],note='纠错')))
    assert int(remaining())==int(row['sea'])-1


def test_upload_replay_and_stale_worker_cannot_override_success(clients,monkeypatch):
    p,r=clients[:2]
    _,b,path=create_v4_draft(p)
    raw=example_book()
    def upload(blob):
        return p.post(P+'/imports',data=dict(kind='plan',warehouse='UK_MAIN',version_id=b['current_id']),
            files={'file':('x.xlsx',blob)},headers={'Idempotency-Key':'repeat'})
    jid=ok(upload(raw))['id']
    assert ok(upload(raw))['id']==jid
    assert upload(raw+b'changed').status_code==409
    assert len(ok(p.get(P+path+'/file-jobs')))==1
    assert [j['id'] for j in ok(p.get(P+'/file-jobs'))]==[jid]
    assert not ok(r.get(P+'/file-jobs'))
    assert r.get(P+path+'/file-jobs').status_code==403
    job,attempt=jobs.claim_job(with_attempt=True)
    assert jid==job
    original=jobs.validated_upload
    def pause(*args):
        monkeypatch.setattr(jobs,'validated_upload',original)
        with SessionLocal.begin() as store:store.get(Job,jid).lease=1
        newer=jobs.claim_job(with_attempt=True)
        assert newer==(jid,attempt+1)
        jobs.run_job(*newer)
        raise ValueError('first worker failure')
    monkeypatch.setattr(jobs,'validated_upload',pause)
    jobs.run_job(job,attempt)
    final=ok(p.get(P+path+'/file-jobs'))[0]
    assert final['state']=='DONE' and final['attempts']==2 and not final['error']


def test_handover_scoped_atomic_and_original_owner_retained(clients):
    p,r,a,other=clients
    url,vid,current=split(p,r)
    with SessionLocal() as db:
        ids=dict(db.execute(select(User.username,User.id)).all())
    admin_id=ok(a.get(P+'/session-state'))['user']['id']
    reviewer_id=ok(r.get(P+'/session-state'))['user']['id']
    batch=url.split('/')[-1]
    src=ids['planner']
    path='/users/'+src+'/handover'
    def pick():
        return next(x for x in ok(a.get(P+'/user-handover?source='+src)) if x['id']==batch)
    work=pick()
    assert work['outstanding']==45
    data=dict(plans={batch:work['token']},reason='换岗',target=ids['spain'])
    assert post(p,path,data).status_code==403 and post(a,path,data).status_code==403
    assert post(a,path,dict(data,target=reviewer_id)).status_code==409
    assert post(a,path,dict(data,plans={batch:'stale'},target=admin_id)).status_code==409
    ok(a.patch(P+'/users/'+src,json=dict(active=False)))
    ok(post(a,path,dict(data,target=admin_id)))
    current_orders=ok(a.get(P+url+'/orders'))
    assert current_orders['can_edit']
    line=current_orders['rows'][0]
    ok(post(a,url+'/orders',order(vid,0,[dict(id=line['id'],sea='1',air='0')])))
    assert all(x['id']!=batch for x in ok(a.get(P+'/user-handover?source='+src)))
    assert p.get(P+url+'/orders').status_code==401
    with SessionLocal() as db:
        event=db.scalar(select(Audit).where(Audit.batch_id==batch,Audit.action=='移交计划'))
        assert event.detail['from_id']==src and event.detail['to_id']==admin_id


def test_server_page_counts_order_scope_and_search(clients):
    p,r,a,other=clients
    for i in range(14):
        ok(post(p,'/batches',dict(warehouse='UK_MAIN',period='2026-12',title=f'XY {i:03d}')))
    def page(user=p,**kw):
        return ok(user.get(P+'/batch-page',params=kw))
    all_rows=ok(p.get(P+'/batches'))
    first=page()
    assert first['counts']['all']==len(all_rows) and len(first['rows'])==12
    last=page(page=99)
    assert last['page']==2 and last['start']==12
    assert {x['id'] for x in first['rows']+last['rows']}=={x['id'] for x in all_rows}
    assert page(search='ＸＹ ００３ 英国')['total']==1
    assert page(category='pending',search='xy')['total']==14
    assert page(owner='invalid')['total']==page(view='history',search='xy')['total']==0
    assert page(other,warehouse='UK_MAIN')['total']==0
    assert page(search='XY',state='awaitingFinal')['total']==0
    assert page(search='XY',end='2020-01-01T00:00:00')['total']==0
    url,vid,_=split(p,r)
    assert page(search='nothing')['due']==45
    assert len(ok(p.get(P+'/order-queue')))==1
    assert not ok(other.get(P+'/order-queue'))
    row=ok(p.get(P+url+'/orders'))['rows'][0]
    ok(post(p,url+'/orders',order(vid,0,[dict(id=row['id'],sea=row['sea'],air='0')])))
    assert page()['due']==44
    assert page(r)['counts']['all']==len(ok(r.get(P+'/batches')))


def test_previous_owner_can_never_claim_after_handover(clients):
    p,r,a=clients[:3]
    _,b,path=create_v4_draft(r)
    import_file(r,path,example_book())
    source=ok(r.get(P+'/session-state'))['user']['id']
    target=ok(p.get(P+'/session-state'))['user']['id']
    work=next(x for x in ok(a.get(P+'/user-handover?source='+source)) if x['id']==b['id'])
    ok(post(a,'/users/'+source+'/handover',dict(target=target,plans={b['id']:work['token']},reason='换岗')))
    assert not ok(r.get(P+'/file-jobs'))
    report=ok(p.get(P+path+'/confirmation'))
    current=ok(p.get(P+path))
    ok(post(p,path+'/submit',dict(revision=current['revision'],issue_hash=report['issue_hash'])))
    active=ok(r.get(P+path))
    assert active['previous_owner']
    revision=active['revision']
    assert post(r,path+'/claim',dict(revision=revision)).status_code==403
    assert b['id'] not in {x['id'] for x in ok(r.get(P+'/batch-page?category=pending'))['rows']}
    ok(post(a,path+'/claim',dict(revision=revision)))
