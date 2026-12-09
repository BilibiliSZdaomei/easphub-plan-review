from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import select

from backend.db import SessionLocal, WorkflowMail, Audit
from backend.jobs import run_job
from test_api import P, clients, ready, claim, post


def ok(response):
    assert response.status_code==200,response.text[:350] if response.status_code!=200 else ''
    return response.json()


def test_release_round_returns_only_declined_and_preserves_prior_authorizations(clients):
    planner,reviewer,_,other=clients
    batch,draft=ready(planner)
    base='/versions/'+draft['id']
    ok(post(planner,base+'/submit',{'revision':draft['revision']}))
    version=claim(reviewer,base)
    released=version['items'][0]
    remaining=version['items'][1:]
    code=released['input']['material_code']
    signed=ok(post(reviewer,base+'/reviews',{'revision':version['revision'],'ids':[released['id']],'decision':'APPROVED'}))
    partial=ok(reviewer.get(P+base,params={'q':code}))
    assert partial['review_groups']['all']=={'reviewed':1,'pending':0}
    assert partial['summary']['total']==len(version['items'])
    for tab,amounts in partial['review_groups'].items():
        if tab in ('all','attention','ABOVE','BELOW','WITHIN','MANUAL','EXEMPT','pending','reviewed','turnover','delay'):
            for stage in ('pending','reviewed'):
                assert ok(reviewer.get(P+base,params={'q':code,'filter':tab+'/'+stage}))['total']==amounts[stage]
    early=post(reviewer,base+'/return',{'mode':'release_approved','revision':signed['revision']})
    assert early.status_code==422
    negative=ok(post(reviewer,base+'/reviews',{'revision':signed['revision'],'ids':[r['id'] for r in remaining],'decision':'REJECTED'}))
    body={'revision':negative['revision'],'mode':'release_approved'}
    assert post(reviewer,base+'/return',{'revision':negative['revision']}).status_code==409
    change=ok(post(reviewer,base+'/return',body,key='one-round-release'))
    assert ok(post(reviewer,base+'/return',body,key='one-round-release'))==change
    assert post(reviewer,base+'/return',body).status_code==409
    assert change['released_count']==1 and change['returned_count']==len(remaining)
    milestones=ok(planner.get(P+'/batches/'+batch['id']+'/workflow'))['items']
    returned,release=milestones[-2:]
    assert [returned['action'],release['action']]==['退回修改','放行备料']
    assert returned['at']<release['at'] and returned['seq']==release['seq']==1
    assert returned['detail']['next_seq']==2 and returned['detail']['selected_count']==len(remaining)
    assert release['detail']['count']==returned['detail']['released_count']==1
    next_base='/versions/'+change['version_id']
    revised=ok(planner.get(P+next_base))
    assert {r['id'] for r in revised['items']}=={r['id'] for r in remaining}
    assert all(r['return_requested'] and not r['decision'] for r in revised['items'])
    old=ok(reviewer.get(P+base))
    assert old['state']=='RELEASED_WITH_RETURNS'
    material_url=P+'/batches/'+batch['id']+'/released.xlsx'
    assert other.get(material_url).status_code==403
    def lines():
        return list(load_workbook(BytesIO(planner.get(material_url).content),read_only=True).active.values)[1:]
    first,=lines()
    assert (first[1],first[2])==(1,code) and first[7] and first[8] and first[9]
    old_job=ok(post(planner,'/exports',{'version_id':draft['id']}))
    run_job(old_job['id']);done=ok(planner.get(P+'/jobs/'+old_job['id']))
    export=load_workbook(BytesIO(planner.get(done['download_url']).content),data_only=True)['计划审核结果']
    header={c.value:c.column for c in export[1]}
    for row in list(export.values)[1:]:
        def value(key):return row[header[key]-1]
        expected=float(released['input']['sea_plan_qty']) if value('物料号')==code else 0
        assert value('本版可执行海运量')==expected
    assert post(planner,next_base+'/items',{'revision':revised['revision'],'items':[dict(material_code=code,sea_plan_qty=1)]}).status_code==409
    # Reusing the original quantity sheet must never duplicate a previously released part.
    keep=remaining[0]['input']['material_code']
    content=('物料号,海运计划,空运计划\n'+code+',999,0\n'+keep+',2,0\n').encode('utf-8-sig')
    up=ok(planner.post(P+'/imports',files={'file':('change.csv',content)},data={'warehouse':'UK_MAIN','kind':'plan','version_id':revised['id']}))
    run_job(up['id'])
    saved=ok(post(planner,'/imports/'+up['id']+'/commit',{'version_id':revised['id'],'revision':revised['revision'],'mode':'update_quantities'}))
    assert saved['skipped_released']==1 and lines()==[first]
    ok(post(planner,next_base+'/submit',{'revision':saved['revision']}))
    round_two=claim(reviewer,next_base)
    ok(post(reviewer,next_base+'/finalize',{'revision':round_two['revision']}))
    final=lines()
    assert len(final)==len(version['items']) and len({r[2] for r in final})==len(final)
    assert final[0]==first and set(r[1] for r in final[1:])=={2}
    second_only=planner.get(material_url,params={'version_id':revised['id']})
    assert 'V2.xlsx' in second_only.headers['content-disposition']
    assert list(load_workbook(BytesIO(second_only.content),read_only=True).active.values)[1:]==final[1:]
    assert planner.get(material_url,params={'version_id':'missing'}).status_code==404
    assert ok(planner.get(P+'/batches/'+batch['id']))['released_count']==len(final)
    with SessionLocal() as db:
        assert db.scalar(select(Audit.id).where(Audit.version_id==draft['id'],Audit.action=='放行备料'))
        mails=db.scalars(select(WorkflowMail).where(WorkflowMail.batch_id==batch['id'],WorkflowMail.kind=='RELEASE_RETURN')).all()
        assert mails and all(m.payload['approved_count']==1 and m.payload['flagged_count']==len(remaining) for m in mails)
        assert all(m.payload['row_count']==len(version['items']) for m in mails)

