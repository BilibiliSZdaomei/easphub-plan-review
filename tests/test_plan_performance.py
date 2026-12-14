"""Keep cached reads, partial saves and filtered selections equivalent to a fresh read."""
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction

import pytest
from sqlalchemy import select

from backend import plan_issues, services, version_rows
from backend.db import SessionLocal, User, Version
from backend.rules import turnover_and_delay, turnover_sales_basis
from backend.table_query import query_items
from test_api import clients, current, post, P


def large_draft(planner):
    _,draft=current(planner)
    with SessionLocal.begin() as db:
        version=db.get(Version,draft['id'])
        original=version.items
        rows=[]
        for i in range(150):
            row=deepcopy(original[i%len(original)])
            row['id']=f'row-{i}'
            row['input']['material_code']=f'P-{i:04d}'
            rows.append(row)
        version.items=rows
        db.flush()
        return '/versions/'+version.id,version.id,version.revision


def test_warning_overlay_does_not_change_the_saved_index(clients,monkeypatch):
    planner,other,_,foreign=clients
    path,vid,revision=large_draft(planner)
    calls=[]
    calculate=plan_issues.row_warnings

    def tracked(source,*args):
        calls.append(source['material_code'])
        return calculate(source,*args)

    def preview(**kwargs):
        reply=post(planner,path+'/issue-preview',dict(revision=revision,**kwargs))
        assert reply.status_code==200,reply.text
        return reply.json()

    monkeypatch.setattr(plan_issues,'row_warnings',tracked)
    saved=preview()
    assert len(calls)==150
    assert preview(page=999)['rows']==preview(page=saved['pages'])['rows']
    assert len(calls)==150
    change={'row-135':{'air_plan_qty':'1'},'row-1':{'sea_plan_qty':'-5'}}
    edited=preview(edits=change)
    assert calls[150:]==['P-0001','P-0135']
    assert preview()==saved
    assert edited['edit_impact']['after']['rows']==2
    for user in (other,foreign):
        assert post(user,path+'/issue-preview',dict(revision=revision)).status_code==403
    reply=planner.patch(P+path+'/items',json=dict(revision=revision,changes=[{'id':k,'values':v} for k,v in change.items()]))
    assert reply.status_code==200,reply.text
    old=revision
    revision=reply.json()['revision']
    assert revision==old+1
    assert post(planner,path+'/issue-preview',dict(revision=old)).status_code==409
    assert planner.patch(P+path+'/items',json=dict(revision=old,changes=[])).status_code==409
    updated=preview()
    assert len(calls)==154
    for key in ('counts','reminders','affected','rows','pages'):
        assert updated[key]==edited[key]
    # A cold worker must see exactly the same content as the writing worker.
    monkeypatch.setattr(version_rows,'_cache',version_rows.RevisionRows())
    monkeypatch.setattr(plan_issues,'_saved_warnings',plan_issues.OrderedDict())
    assert preview()==updated
    with SessionLocal() as db:
        version=db.get(Version,vid)
        assert version.items[1]['input']['sea_plan_qty']=='-5'
        assert version.items[135]['input']['air_plan_qty']=='1'
        assert version.row_counts==services.summary(version.items)
    undo=post(planner,path+'/undo',dict(revision=revision))
    assert undo.status_code==200,undo.text
    revision=undo.json()['revision']
    assert preview()=={**saved,'revision':revision}
    redo=post(planner,path+'/redo',dict(revision=revision))
    assert redo.status_code==200,redo.text
    revision=redo.json()['revision']
    assert preview()=={**updated,'revision':revision}


def test_partial_draft_rollback_does_not_publish_a_phantom_revision(clients,monkeypatch):
    planner=clients[0]
    path,vid,revision=large_draft(planner)
    monkeypatch.setattr(version_rows,'_cache',version_rows.RevisionRows())
    snapshot=post(planner,path+'/table',{}).json()
    first=snapshot['items'][0]
    values=dict(revision=revision,changes=[dict(id=first['id'],values={'sea_plan_qty':'123'})])
    with pytest.raises(RuntimeError,match='rollback test'):
        with SessionLocal.begin() as db:
            user=db.scalar(select(User).where(User.username=='planner'))
            assert services.patch_items(db,user,vid,values)['revision']==revision+1
            raise RuntimeError('rollback test')
    assert post(planner,path+'/table',{}).json()==snapshot
    values['changes'][0]['values']['sea_plan_qty']='321'
    assert planner.patch(P+path+'/items',json=values).status_code==200
    row=post(planner,path+'/table',{}).json()['items'][0]
    assert row['input']['sea_plan_qty']=='321'
    with SessionLocal() as db:
        assert db.get(Version,vid).items[0]['input']['sea_plan_qty']=='321'


def test_header_reads_do_not_materialize_rows_or_bypass_permissions(clients,monkeypatch):
    planner,reviewer,_,foreign=clients
    path,vid,rev=large_draft(planner)
    def no_rows(*args,**kw):
        pytest.fail('Metadata-only access unexpectedly loaded the plan')

    from backend.plans import access
    monkeypatch.setattr(access,'hydrate_read_rows',no_rows)
    for endpoint in ('/activity','/material-basis?code=P-0001'):
        assert planner.get(P+path+endpoint).status_code==200
        assert foreign.get(P+path+endpoint).status_code==403
    assert post(foreign,path+'/issue-preview',{'revision':rev}).status_code==403
    with SessionLocal() as db:
        from sqlalchemy import inspect
        user=db.scalar(select(User).where(User.username=='planner'))
        _,version=services.read_projection(db,user,vid,rows=False)
        assert {'items','row_counts','created_at','submitted_at','finalized_at',
                'reviewer_id','reviewer_name'}<=inspect(version).unloaded


def test_pinned_progress_agrees_with_filtered_rows_and_master_abc():
    from backend.table_query import review_group_progress

    def row(code, abc, decision=None, *, air=False, modified=False, error=False):
        return dict(id=code,input={'material_code':code,'material_abc':abc},
                    decision={'status':decision} if decision else None,
                    adjustment={'quantity':1} if modified else None,
                    result=dict(errors=[],quantity_status='BELOW',review_mode='NORMAL',
                                data_status='ERROR' if error else 'OK',manual_flags=['AIR'] if air else []))

    rows=[row('UK1',' A ',air=True,modified=True),row('UK2','B','APPROVED',air=True,error=True),
          row('UK3','b','REJECTED',modified=True),row('UK4','C'),row('OTHER','A',error=True)]
    rows[1]['result']['master_basis']={'values':{'material_abc':'a'}}
    groups=review_group_progress(query_items(rows,q='uk'))
    assert groups['all']==groups['BELOW']=={'reviewed':2,'pending':2}
    assert groups['abc:A']==groups['air']==groups['modified']=={'reviewed':1,'pending':1}
    assert groups['ERROR']==groups['abc:B']==groups['rejected']=={'reviewed':1,'pending':0}
    assert groups['abc:C']=={'reviewed':0,'pending':1}
    for category in ('all','BELOW','air','modified','ERROR','abc:A','abc:B','abc:C','rejected'):
        for stage,count in groups[category].items():
            assert len(query_items(rows,q='uk',filter=category+'/'+stage))==count


def test_stage_filters_never_widen_the_selected_category():
    def row(id_,air,decision,abc):
        return dict(id=id_,input={'material_abc':abc},decision=decision,
                    result=dict(data_status='ERROR' if air else 'OK',manual_flags=['AIR'] if air else []))
    rows=[row(1,True,None,'A'),row(2,False,None,'B'),row(3,False,{'status':'APPROVED'},'A')]
    for key in ('air/pending','ERROR/pending','abc:A/pending'):
        assert [r['id'] for r in query_items(rows,filter=key)]==[1]
    assert query_items(rows,filter='air/reviewed')==[]
    assert [r['id'] for r in query_items(rows,filter='abc:A/reviewed')]==[3]


def test_draft_receipt_matches_page_after_commit_and_rejects_invalid_projection(clients):
    planner=clients[0]
    path,vid,rev=large_draft(planner)
    payload=dict(revision=rev,changes=[dict(id='row-149',values={'sea_plan_qty':'9000'})])
    view=dict(page=1,page_size=150,sort_key='sea_plan_qty',sort_direction='desc')
    invalid=planner.patch(P+path+'/items',json={**payload,'table_view':{**view,'sort_key':'unknown'}})
    assert invalid.status_code==422
    with SessionLocal() as db:
        assert db.get(Version,vid).revision==rev
    saved=planner.patch(P+path+'/items',json={**payload,'table_view':view})
    assert saved.status_code==200,saved.text
    receipt=saved.json()
    page=receipt['table']
    assert page['revision']==receipt['revision']==rev+1
    assert page['page_ids'][0]=='row-149'
    assert page['items'][0]['input']['sea_plan_qty']=='9000'
    assert page['undo'] and len(page['page_ids'])==150
    fresh=post(planner,path+'/table?window_size=64&page_size=150&sort_key=sea_plan_qty&sort_direction=desc',{}).json()
    for key in ('items','summary','page_ids','page_positions','revision','undo','redo','batch_updated_at'):
        assert page[key]==fresh[key]
    assert planner.patch(P+path+'/items',json={**payload,'table_view':view}).status_code==409


@pytest.mark.parametrize('raw',[
    ['1','0','0'],['0.14','0.1','0.76'],['2','1','3'],['2.005','1.001','3.0004']
])
def test_turnover_limits_keep_exact_fraction_boundaries(raw):
    labels=list('abcdef')
    item={'monthly_sales':dict(zip(labels,['0']*3+raw)),'month_labels':labels}
    average=sum(map(Decimal,raw))/3
    total=sum(Fraction(v) for v in raw)
    fields=dict(avg_sales_3m=average,avg_sales_6m=average/2,vehicle_parc=500)
    basis=turnover_sales_basis(item,fields,average)
    assert basis==(total,3)
    params=dict(delay_vehicle_parc=100,delay_on_hand_months=Decimal('1.5'),delay_net_months=3,
                turnover_low_months=Decimal('1.5'),turnover_high_months=3)
    for offset in ('-0.000000000000000001','0','0.000000000000000001'):
        net=sum(map(Decimal,raw))+Decimal(offset)
        stock=net/2
        fields.update(on_hand_qty=stock,open_order_net_qty=net)
        for future in (stock,net):
            timing=turnover_and_delay(fields,average,future,False,False,params,True,basis)
            assert timing['delay_replenishment']==(Fraction(stock)>total/2 and Fraction(net)>total)
            expected='周转过低' if Fraction(future)<total/2 else '周转过高' if Fraction(future)>total else None
            assert timing['turnover_warning']==expected
