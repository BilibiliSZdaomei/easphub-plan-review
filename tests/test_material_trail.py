from io import BytesIO

from openpyxl import Workbook, load_workbook
from sqlalchemy import event, select

from backend import material_trail
from backend.db import Audit, Batch, MaterialEvent, SessionLocal, User, Version, uid
from backend.material_capture import material_key
from backend.material_trail_workbook import Pages
from test_api import P, claim, clients, post, ready


def ok(response):
    assert response.status_code==200,response.text[:250]
    return response.json()


def test_handoff_workbook_freezes_complete_business_data_and_review_succession(clients):
    planner,first,second,outside=clients
    with SessionLocal.begin() as db:
        db.scalar(select(User).where(User.username=='planner')).name='林岚 Lin'
        db.scalar(select(User).where(User.username=='test_reviewer')).name='许宁 Ning'
    batch,version=ready(planner)
    base='/versions/'+version['id']
    url=P+base+'/material-trail'
    rows=version['items'][:2]
    code=rows[0]['input']['material_code']
    second_user=ok(second.get(P+'/me'))['user']
    ok(post(planner,base+'/submit',{'revision':version['revision']}))
    revision=claim(first,base)['revision']
    signed=ok(post(first,base+'/reviews',{'revision':revision,'ids':[rows[0]['id']],
                                           'decision':'REJECTED','reason':'=first signed note'}))
    assigned=ok(post(first,base+'/transfer',{'revision':signed['revision'],'reviewer_id':second_user['id']}))
    handoff=ok(planner.get(P+base))['last_handoff']['id']
    ok(post(second,base+'/reviews',{'revision':assigned['revision'],'ids':[rows[0]['id']],
                                     'decision':'APPROVED','reason':'later decision'}))
    params={'material_code':code.lower(),'handoff':handoff}
    historical=ok(planner.get(url,params=params))
    assert all(not i['material_code'] or i['material_code']==code for i in historical['items'])
    assert any(i['action']=='转交复审' and i['status']=='REJECTED' and i['recipient']==second_user['name'] for i in historical['items'])
    assert 'later decision' not in str(historical)
    latest=ok(second.get(url,params={'material_code':code}))
    decisions=[i for i in latest['items'] if i['action']=='保存行复审']
    assert len(decisions)==2
    assert any(c['field']=='decision.reason' and c['before']=='=first signed note' and c['after']=='later decision'
               for c in decisions[0]['changes'])
    assert outside.get(url+'.xlsx',params=params).status_code==403
    assert second.get(url,params={'handoff':'bogus'}).status_code==404
    book=load_workbook(BytesIO(planner.get(url+'.xlsx',params=params).content),read_only=True)
    data=list(book['各版物料数据'].values)
    headers=list(data[0])
    assert len(data)==2 and data[1][headers.index('物料号')]==code
    assert str(data[1][headers.index('海运计划')])==str(rows[0]['input']['sea_plan_qty'])
    assert data[1][headers.index('复审备注')]=='=first signed note'
    assert list(book['各版物料数据'].rows)[1][headers.index('复审备注')].data_type=='s'
    events=list(book['物料操作记录'].values)
    keys={k:i for i,k in enumerate(events[0])}
    assert any(row[keys['操作']]=='提交复审' and row[keys['操作人']]=='林岚 Lin（计划员）' for row in events[1:])
    assert any(row[keys['操作']]=='保存行复审' and row[keys['操作人']]=='许宁 Ning（复审员）' for row in events[1:])
    assert 'later decision' not in str(events)
    book.close()


def test_legacy_rows_only_report_documented_values(clients):
    planner,*_=clients
    batch,version=ready(planner)
    with SessionLocal.begin() as db:
        b=db.get(Batch,batch['id'])
        v=db.get(Version,version['id'])
        user=db.scalar(select(User).where(User.username=='test_reviewer'))
        row=v.items[0]
        meta=dict(user_id=user.id,warehouse=b.warehouse,batch_id=b.id,version_id=v.id)
        db.add(Audit(**meta,action='修改计划',created_at='2030-01-01T08:00:00+00:00',
                     detail={'changes':[{'id':row['id'],'values':{'sea_plan_qty':'999'}}]}))
        old=Audit(**meta,action='转交复审',created_at='2030-01-01T09:00:00+00:00',
                  detail={'from_reviewer_name':'A','reviewer_name':'B',
                          'handoff_rows':{row['id']:['REJECTED','A','2030-01-01',0,'u']},'handoff_notes':['old signature']})
        db.add(old)
        db.flush()
        params={'material_code':row['input']['material_code'],'handoff':old.id}
        result=material_trail.page(db,b,v,**params)
        assert result['legacy_partial']
        change=next(i for i in result['items'] if i['legacy'] and i['action']=='修改计划')['changes'][0]
        assert not change['before_known'] and change['before'] is None and change['after']=='999'
        book=load_workbook(BytesIO(material_trail.workbook(db,b,v,**params)),read_only=True)
        snap=list(book['各版物料数据'].values)
        sea=snap[0].index('海运计划')
        assert snap[1][sea] is None and 'old signature' in snap[1]
        book.close()


def test_xlsx_literal_long_text_is_lossless_across_sheets(monkeypatch):
    import backend.material_trail_workbook as exporter
    monkeypatch.setattr(exporter,'EXCEL_ROWS',3)
    book=Workbook(write_only=True)
    sheet=Pages(book,'试验',['物料号','文字'],[20,50],False)
    text='='+('😀原文'*20000)
    sheet.add(['00016'],[text])
    sheet.finish()
    stream=BytesIO()
    book.save(stream)
    read=load_workbook(BytesIO(stream.getvalue()),read_only=True)
    data=[row for ws in read for row in list(ws.rows)[1:]]
    assert len(read.sheetnames)>1 and all(r[0].value=='00016' and r[1].data_type=='s' for r in data)
    assert ''.join(r[1].value for r in data)==text
    read.close()


def test_same_timestamp_old_handoff_excludes_ambiguous_uuid_peers_in_both_books(clients):
    planner,*_=clients
    batch,version=ready(planner)
    with SessionLocal.begin() as db:
        b=db.get(Batch,batch['id'])
        v=db.get(Version,version['id'])
        row=v.items[0]
        stamp='2030-01-01T12:00:00+00:00'
        meta=dict(user_id=b.owner,warehouse=b.warehouse,batch_id=b.id,version_id=v.id)
        handoff=Audit(**meta,id='8'*32,created_at=stamp,action='转交复审',
                      detail={'from_reviewer_name':'Before','reviewer_name':'After','handoff_rows':{},
                              'handoff_notes':[],'progress':{'total':len(v.items),'reviewed':0,'pending':len(v.items)}})
        db.add(handoff)
        for uid_,when in [('1'*32,stamp),('f'*32,stamp),('c'*32,'2030-01-01T11:59:59+00:00')]:
            db.add(Audit(**meta,id=uid_,created_at=when,action='保存行复审',
                         detail={'ids':[row['id']],'decision':'REJECTED','reason':'signed-'+uid_}))
        db.flush()
        result=material_trail.page(db,b,v,handoff=handoff.id)
        ids={i['event_id'] for i in result['items']}
        assert result['ambiguous_handoff'] and handoff.id in ids and 'c'*32 in ids
        assert '1'*32 not in ids and 'f'*32 not in ids
    url=P+'/versions/'+version['id']
    for path in ('/material-trail.xlsx','/review-ledger.xlsx'):
        response=planner.get(url+path,params={'handoff':handoff.id})
        assert response.status_code==200
        book=load_workbook(BytesIO(response.content),read_only=True)
        data='\n'.join(str(r) for ws in book for r in ws.values)
        assert 'signed-'+'c'*32 in data and '先后不明' in data
        assert 'signed-'+'1'*32 not in data and 'signed-'+'f'*32 not in data
        book.close()


def test_single_material_page_cost_is_bounded_for_a_thousand_operations(clients):
    planner,*_=clients
    batch,version=ready(planner)
    with SessionLocal.begin() as db:
        b=db.get(Batch,batch['id'])
        v=db.get(Version,version['id'])
        row=v.items[0]
        code=row['input']['material_code']
        stamps=[uid() for _ in range(1000)]
        db.execute(Audit.__table__.insert(),[
            dict(id=stamp,user_id=b.owner,action='保存行复审',batch_id=b.id,version_id=v.id,
                 detail={'material_trace':1,'actor_name':'Test'},created_at=f'2030-01-01T10:00:00.{i:06d}+00:00')
            for i,stamp in enumerate(stamps)])
        db.execute(MaterialEvent.__table__.insert(),[
            dict(audit_id=stamp,row_id=row['id'],batch_id=b.id,version_id=v.id,material_key=material_key(code),
                 code=code,name='Demo',operation='updated',before={'decision.reason':'a'},after={'decision.reason':'b'})
            for stamp in stamps])
        statements=[]
        def track(*args):
            statements.append(1)
        connection=db.connection()
        event.listen(connection,'before_cursor_execute',track)
        try:
            result=material_trail.page(db,b,v,material_code=code,page=12)
        finally:
            event.remove(connection,'before_cursor_execute',track)
        assert result['total']>=1000 and len(result['items'])==25
        assert len(statements)<75
