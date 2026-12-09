from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import select

from backend.db import Audit, SessionLocal, User, audit
from test_api import P, claim, clients, post, ready


def ok(response):
    assert response.status_code==200,response.text[:300] if response.status_code!=200 else ''
    return response.json()


def test_review_handoff_preserves_line_state_and_who_reviewed_it(clients):
    planner,first,second,outside=clients
    with SessionLocal.begin() as db:
        db.scalar(select(User).where(User.username=='test_reviewer')).name='许宁 Ning'
        db.scalar(select(User).where(User.username=='test_steward')).name='韩晴 Qing'
    batch,draft=ready(planner)
    base='/versions/'+draft['id']
    latest=P+base+'/review-ledger'
    ok(post(planner,base+'/submit',{'revision':draft['revision']}))
    revision=claim(first,base)['revision']
    signer=ok(first.get(P+'/me'))['user']
    recipient=ok(second.get(P+'/me'))['user']
    ordinary=next(r for r in draft['items'] if r['approval_status']=='APPROVED')
    exceptional=next(r for r in draft['items'] if r['approval_status']=='EXCEPTION_APPROVED')
    ids=[ordinary['id'],exceptional['id']]
    note='=literal test note'
    reviewed=ok(post(first,base+'/reviews',{'revision':revision,'ids':ids,'decision':'APPROVED','reason':note}))
    undone=ok(post(first,base+'/undo',{'revision':reviewed['revision']}))
    redone=ok(post(first,base+'/redo',{'revision':undone['revision']}))
    assigned=ok(post(first,base+'/transfer',{'revision':redone['revision'],'reviewer_id':recipient['id']}))
    assert ok(second.get(P+base+'/review-head'))['revision']==assigned['revision']
    assert outside.get(P+base+'/review-head').status_code==403
    header=ok(second.get(P+base))['last_handoff']
    snap=header['id']
    counts=header['progress']
    assert counts['approved']==counts['exception']==1 and counts['reviewed']==2
    assert counts['pending']==len(draft['items'])-2
    assert header['sender']==signer['name'] and header['recipient']==recipient['name']
    changed=ok(post(second,base+'/reviews',{'revision':assigned['revision'],'ids':[ids[0]],'decision':'REJECTED','reason':'second decision'}))
    now=ok(second.get(latest,params={'status':'REJECTED'}))
    assert now['total']==1 and now['items'][0]['reviewer']==recipient['name']
    historical=ok(second.get(latest,params={'handoff':snap,'q':ordinary['input']['material_code']}))
    assert historical['total']==1 and historical['progress']==counts
    team,=historical['reviewers']
    assert team['name']==signer['name'] and team['reviewed']==2 and team['EXCEPTION_APPROVED']==1
    line=historical['items'][0]
    assert (line['reviewer'],line['status'],line['note'])==(signer['name'],'APPROVED',note)
    assert line['at'] and line['at']<=header['at']
    back=ok(post(second,base+'/transfer',{'revision':changed['revision'],'reviewer_id':signer['id']}))
    assert back['reviewer_id']==signer['id']
    assert ok(first.get(P+base))['last_handoff']['progress']['rejected']==1
    assert len(ok(first.get(latest))['transfers'])==2
    for person in (first,second,planner):
        assert person.get(latest,params={'handoff':snap}).status_code==200
    for path in (latest,latest+'.xlsx'):
        assert outside.get(path,params={'handoff':snap}).status_code==403
        assert first.get(path,params={'handoff':'missing'}).status_code==404
    response=second.get(latest+'.xlsx',params={'handoff':snap})
    assert response.status_code==200 and 'attachment' in response.headers['content-disposition']
    book=load_workbook(BytesIO(response.content))
    assert book.sheetnames[:5]==['记录范围','逐行复审','复审员统计','转交记录','操作流水']
    assert len(book.sheetnames)>5
    rows={r[0].value:r for r in list(book['逐行复审'].rows)[1:]}
    r=rows[ordinary['input']['material_code']]
    assert len(rows)==len(draft['items']) and r[3].value=='许宁 Ning（复审员）' and r[4].is_date
    assert all(values[3].value is None for values in rows.values() if values[2].value=='待复审')
    assert r[5].value==note and r[5].data_type=='s'
    assert book['转交记录'].max_row==2
    assert book['复审员统计']['A2'].value=='许宁 Ning（复审员）'
    assert list(book['转交记录'].values)[1][1:3]==('许宁 Ning（复审员）','韩晴 Qing（复审员）')
    actor_rows=book['物料操作记录'].values
    headers=next(actor_rows)
    assert any(row[headers.index('操作')]=='提交复审' and row[headers.index('操作人')]=='账号「计划员 · 英国」（计划员）'
               for row in actor_rows)
    history=list(book['操作流水'].values)
    assert book.active.title=='操作流水'
    assert any(row[1]=='许宁 Ning（复审员）' and row[2]=='转交复审' and row[6]=='韩晴 Qing（复审员）' for row in history)
    assert not any('second decision' in row for row in history)
    for action in ('保存行复审','撤销明细操作','重做明细操作'):
        entry,=[row for row in history if row[2]==action]
        assert entry[3]==len(ids)
    detail=list(book['物料操作记录'].values)
    field={name:index for index,name in enumerate(detail[0])}
    for action,material,decision in [('撤销明细操作',ordinary,'待复审'),('重做明细操作',exceptional,'例外批准')]:
        assert any(row[field['操作']]==action and row[field['物料号']]==material['input']['material_code']
                   and row[field['复审决定']]==decision for row in detail[1:])
    book.close()
    latest_book=load_workbook(BytesIO(first.get(latest+'.xlsx',params={'lang':'en'}).content),read_only=True)
    assert 'Review activity' in latest_book.sheetnames and any('second decision' in row for row in latest_book['Review activity'].values)
    assert any(row[1]=='韩晴 Qing (Reviewer)' and row[2]=='Row review' for row in latest_book['Review activity'].values)
    latest_book.close()
    events=ok(first.get(P+'/batches/'+batch['id']))['events']
    assert not any('handoff_rows' in e['detail'] or 'line_statuses' in e['detail'] for e in events)


def test_old_handoff_without_snapshot_does_not_use_current_decisions(clients):
    planner,reviewer,*_=clients
    batch,draft=ready(planner)
    base='/versions/'+draft['id']
    ok(post(planner,base+'/submit',{'revision':draft['revision']}))
    with SessionLocal.begin() as db:
        person=db.scalar(select(User).where(User.username=='test_reviewer'))
        audit(db,person,'转交复审',batch['warehouse'],batch['id'],draft['id'],from_reviewer_name='Old A',reviewer_name='Old B')
        db.flush()
        event=db.scalar(select(Audit.id).where(Audit.version_id==draft['id'],Audit.action=='转交复审'))
    result=ok(reviewer.get(P+base+'/review-ledger'))
    assert result['transfers'][0]['progress'] is None
    for suffix in ('','.xlsx'):
        assert reviewer.get(P+base+'/review-ledger'+suffix,params={'handoff':event}).status_code==409

