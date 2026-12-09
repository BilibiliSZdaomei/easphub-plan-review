from sqlalchemy import event, select

from backend.db import Audit, Batch, MaterialEvent, SessionLocal, Version, uid
from backend.material_capture import material_key
from backend.material_trail import event_summaries
from test_api import P, clients, ready


def test_repeated_downloads_are_distinct_operations_with_searchable_paged_lines(clients):
    planner, _, _, outside = clients
    batch, version = ready(planner)
    path = P+'/versions/'+version['id']+'/material-trail'
    with SessionLocal.begin() as db:
        owner = db.scalar(select(Batch.owner).where(Batch.id==batch['id']))
        meta = dict(batch_id=batch['id'], version_id=version['id'])
        # Two real requests at the same instant, by the same person, with identical contents.
        requests = [uid(),uid()]
        for request in requests:
            db.add(Audit(id=request, user_id=owner, action='下载文件', **meta, created_at='2030-01-01T10:00:00+00:00',
                         detail={'material_trace':1,'actor_name':'QA operator','rows':50}))
        db.flush()
        db.execute(MaterialEvent.__table__.insert(),[
            dict(audit_id=request,row_id=str(index),**meta,material_key=material_key(code),code=code,
                 name='Brake pad' if index in (1,40) else 'Pump',operation='included',before={},after={})
            for request in requests for index in range(50) for code in [f'QA-{index:02d}']])
        # Old count-only exports have no demonstrable material identities to display.
        old = Audit(user_id=owner,action='下载文件',**meta,created_at='2029-01-01T10:00:00+00:00',detail={'rows':50})
        db.add(old)
        db.flush()
        old_id = old.id
        scoped = list(event_summaries(db,db.get(Batch,batch['id']),db.get(Version,version['id']),None,
                                      codes={'QA-01','QA-40'},q='下载文件'))
        assert {e['event_id'] for e in scoped}==set(requests)
        assert all(e['affected_count']==e['material_count']==2 for e in scoped)

    def activity(**params):
        response = planner.get(path,params=params)
        assert response.status_code==200,response.text
        return response.json()
    search = activity(q='下载文件')
    assert search['total']==3 and {e['event_id'] for e in search['items']}=={old_id,*requests}
    latest = search['items'][0]
    assert latest['affected_count']==latest['material_count']==latest['matched_count']==50
    assert latest['scope']=='plan'
    assert search['items'][-1]['affected_count']==50 and search['items'][-1]['material_count']==0
    material_search = activity(q='bRaKe PaD')
    assert material_search['total']==2
    assert all(e['matched_count']==2 and e['affected_count']==50 for e in material_search['items'])
    hits = activity(event_id=requests[0],q='bRaKe PaD')
    assert hits['total']==2 and {e['material_code'] for e in hits['items']}=={'QA-01','QA-40'}
    details = [activity(event_id=requests[0],page=p,q='QA operator') for p in (1,2)]
    assert all(d['total']==50 and len(d['items'])==25 for d in details)
    assert len({e['row_id'] for d in details for e in d['items']})==50
    assert all(e['event_id']==requests[0] for d in details for e in d['items'])
    assert activity(material_code='qa-40',q='下载文件')['total']==2
    assert activity(event_id=old_id)['total']==0
    assert planner.get(path,params={'event_id':uid()}).status_code==404
    assert outside.get(path,params={'event_id':requests[0]}).status_code==403


def test_single_line_summaries_keep_changes_and_page_by_operations(clients):
    planner, *_ = clients
    batch, version = ready(planner)
    with SessionLocal.begin() as db:
        b, v = db.get(Batch,batch['id']), db.get(Version,version['id'])
        meta = dict(batch_id=b.id,version_id=v.id)
        stamps = [uid() for _ in range(65)]
        db.execute(Audit.__table__.insert(), [
            dict(id=stamp,user_id=b.owner,**meta,action='保存行复审',created_at=f'2030-01-01T10:00:00.{i:06d}+00:00',
                 detail={'material_trace':1,'actor_name':'QA signer'}) for i,stamp in enumerate(stamps)])
        db.execute(MaterialEvent.__table__.insert(), [
            dict(audit_id=stamp,row_id='sample',**meta,material_key=material_key('QA-123'),code='QA-123',name='Pump',
                 operation='updated',before={'decision.reason':''},after={'decision.reason':f'Note {i}'})
            for i,stamp in enumerate(stamps)])
        statements = []
        def track(*args):
            statements.append(1)
        connection = db.connection()
        event.listen(connection,'before_cursor_execute',track)
        try:
            exported = list(event_summaries(db,b,v,None,q='QA signer'))
        finally:
            event.remove(connection,'before_cursor_execute',track)
        assert len(statements)<20
        assert [e['event_id'] for e in exported]==stamps
        assert all(e['matched_count']==e['affected_count']==1 and e['material_code']=='QA-123' for e in exported)
        assert exported[-1]['note']=='Note 64'
    path = P+'/versions/'+version['id']+'/material-trail'
    second = planner.get(path,params={'q':'QA signer','page':2}).json()
    assert second['total']==65 and len(second['items'])==25
    assert [e['event_id'] for e in second['items']]==stamps[::-1][25:50]
    assert second['items'][0]['changes'][0]['after']=='Note 39'
