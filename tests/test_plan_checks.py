"""Isolated optional air, overlap and order checks, using synthetic plans."""
from io import BytesIO

from openpyxl import load_workbook
from test_api import clients, P, post
from test_dms import publish
from test_order_execution import order, split
from test_planner_reference import ok
from test_quantity_rounds import table, submit, review
from test_v4_1217 import create_v4_draft, example_book, import_file


def test_restrictions_and_missing_proof_cannot_pass_silently(clients):
    p,r=clients[:2]
    publish(r,('dms.csv','物料编码,DMS备件名称,不可运输方式\nTEST-3,测试三,AIR\nTEST-6,测试六,AIR\n'.encode('utf-8-sig')))
    _,b,path=create_v4_draft(p)
    import_file(p,path,example_book())
    signed=submit(p,r,path)
    rows=table(r,path)
    assert rows['TEST-3']['table_values']['air_allowed']=='冲突'
    preview=ok(r.get(P+path+'/confirmation?stage=finalize'))
    assert {x['code']:x['status'] for x in preview['air_attention']} == {
        'TEST-2':'否','TEST-3':'冲突','TEST-5':'无数据','TEST-6':'否'}
    selected=dict(ids=[t['id'] for t in rows.values()],only_pending=True)
    batch=ok(post(r,path+'/review-summary',selected))
    assert batch['air_attention']==preview['air_attention']
    assert post(r,path+'/finalize',dict(revision=signed['revision'])).status_code==422
    for code in ('TEST-2','TEST-3','TEST-6'):
        data=dict(revision=signed['revision'],ids=[rows[code]['id']],decision='APPROVED',air_confirmed=True,reason='test')
        assert post(r,path+'/reviews',data).status_code==422
    unknown=rows['TEST-5']['id']
    data=dict(revision=signed['revision'],ids=[unknown],decision='APPROVED',air_confirmed=True)
    assert post(r,path+'/reviews',data).status_code==422
    assert post(r,path+'/reviews',dict(data,reason='test',ids=[unknown,rows['TEST-4']['id']])).status_code==422
    review(r,path,[unknown],'APPROVED')
    preview=ok(r.get(P+path+'/confirmation?stage=finalize'))
    assert unknown not in [x['id'] for x in preview['air_attention']]
    assert not any(i['field']=='air_allowed' for t in preview['rows'] if t['id']==unknown for i in t['issues'])
    batch=ok(post(r,path+'/review-summary',selected))
    assert batch['preserved']==1 and batch['count']==4
    assert batch['air_attention']==preview['air_attention']
    review(r,path,[rows['TEST-4']['id']],'APPROVED')
    done=review(r,path,[rows[c]['id'] for c in ('TEST-2','TEST-3','TEST-6')],'REJECTED')
    ok(post(r,path+'/return',dict(mode='release_approved',revision=done['revision'])))
    url=P+'/batches/'+b['id']
    orders=ok(p.get(url+'/orders'))
    assert {row['code'] for row in orders['rows']}=={'TEST-4','TEST-5'}
    for dest in ('/pending.xlsx?stamp='+orders['totals']['stamp'],'/released.xlsx'):
        wb=load_workbook(BytesIO(p.get(url+dest).content),read_only=True,data_only=True)
        header,*lines=wb.active.values
        assert '空运核实' in header and any(row[header.index('空运核实')]=='核对' for row in lines)
        wb.close()


def test_sea_only_and_allowed_air_can_pass_normally(clients):
    p,r=clients[:2]
    _,b,path=create_v4_draft(p)
    book=load_workbook(BytesIO(example_book()))
    for n in (2,3,5,6):
        book.active[f'AC{n}']=0
    buf=BytesIO()
    book.save(buf)
    book.close()
    import_file(p,path,buf.getvalue())
    assert ok(p.get(P+path+'/confirmation'))['air_attention']==[]
    signed=submit(p,r,path)
    assert ok(r.get(P+path+'/confirmation?stage=finalize'))['air_attention']==[]
    ok(post(r,path+'/finalize',dict(revision=signed['revision'])))
    assert len(ok(p.get(P+'/batches/'+b['id']+'/orders'))['rows'])==5


def test_duplicate_registration_and_split_override(clients):
    p,r=clients[:2]
    url,vid,_=split(p,r)
    url+='/orders'
    row=ok(p.get(P+url))['rows'][0]
    data=order(vid,0,[dict(id=row['id'],sea='1',air='0',erp_line='10')])
    original=ok(post(p,url,data))
    data.update(revision=1,reference=' po-123 ')
    conflict=post(p,url,data).json()['detail']
    assert conflict['code']=='duplicate_order'
    assert conflict['matches']==[dict(code=row['code'],side='sea',match='line')]
    qty=dict(data,lines=[dict(id=row['id'],sea='1',air='0')])
    assert post(p,url,qty).json()['detail']['matches']==[dict(code=row['code'],side='sea',match='quantity')]
    assert post(p,url,dict(data,confirm_duplicate=True)).status_code==409
    ok(post(p,url,dict(data,confirm_duplicate=True,note='分批到货')))
    data.update(revision=2)
    data['lines'][0]['erp_line']='20'
    separate=ok(post(p,url,data))
    ok(post(p,url,dict(kind='undo',version_id=vid,revision=3,record_id=separate['id'],note='纠错')))
    ok(post(p,url,dict(data,revision=4)))
    hist=ok(p.get(P+url))['history']
    assert any(e['lines'] and e['lines'][0].get('confirmed_split') for e in hist)
    assert original['id']!=separate['id']


def test_other_plan_quantities_show_releases_orders_and_open_balance(clients):
    p,r=clients[:2]
    url,vid,_=split(p,r)
    line=ok(p.get(P+url+'/orders'))['rows'][0]
    ok(post(p,url+'/orders',order(vid,0,[dict(id=line['id'],sea='1',air='0')])))
    from test_optimization import fifty
    pkg,b,path=create_v4_draft(p)
    import_file(p,path,fifty(pkg))
    data=ok(p.get(P+path+'/confirmation'))['overlaps']
    found=next(x for x in data if x['code']==line['code'])
    assert found['ordered']==['1','0'] and found['released']==[line['sea'],'0']
    assert int(found['pending'][0])==int(line['sea'])-1
    assert not {'id','title','owner','number'}.intersection(found)
    assert found['requested']==[line['sea'],'0']
    from test_quantity_rounds import patch
    rid=table(p,path)[line['code']]['id']
    ok(patch(p,path,rid,sea_plan_qty='0',air_plan_qty='0'))
    assert line['code'] not in {x['code'] for x in ok(p.get(P+path+'/confirmation'))['overlaps']}


def test_upload_preserves_both_sides_of_standard_air_conflict(clients,monkeypatch):
    from backend import v4_sources
    p,r=clients[:2]
    _,b,path=create_v4_draft(p)
    refs={'test-2':['1','2','是'],'test-3':['1','2','否'],'test-6':['1','2','否']}
    monkeypatch.setattr(v4_sources,'reference',lambda db,digest:refs)
    import_file(p,path,example_book())
    signed=submit(p,r,path)
    rows=table(r,path)
    assert rows['TEST-2']['table_values']['air_allowed']=='冲突'
    assert rows['TEST-3']['table_values']['air_allowed']=='冲突'
    preview=ok(r.get(P+path+'/confirmation?stage=finalize'))
    assert {x['code'] for x in preview['air_attention'] if x['status']=='冲突'}=={'TEST-2','TEST-3'}
    assert rows['TEST-6']['table_values']['air_allowed']=='否'
    assert post(r,path+'/reviews',dict(revision=signed['revision'],decision='APPROVED',
                ids=[rows['TEST-2']['id']],air_confirmed=True,reason='test')).status_code==422
