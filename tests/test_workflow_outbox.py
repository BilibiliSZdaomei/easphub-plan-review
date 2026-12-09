import hashlib
from email import policy
from email.parser import BytesParser
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from backend.db import Batch, NotificationEvent, SessionLocal, User, WorkflowMail
from backend.demo import DEMO_PASSWORD
from backend.mail_delivery import mark_sending, reserve_one, settle
from backend.workflow_outbox import _returned_preview, refresh_recipient_email
from backend.workflow_smtp import send_workflow_mail
from test_api import P,clients,current,post
from test_workflow_smtp import smtp


def apply(client,path,body,key=None):
    response=post(client,path,body,key)
    assert response.status_code==200,response.text
    return response.json()


def deliveries(kind):
    with SessionLocal() as db:
        rows = db.scalars(select(WorkflowMail).where(WorkflowMail.kind==kind)).all()
        return {row.recipient_id:row for row in rows}


def test_return_preview_bounds_and_represents_distinct_notes():
    def row(code, note, status='REJECTED', marked=True):
        return {'return_requested':marked, 'input':{'material_code':code, 'material_name':'合成配件'}, 'result':{},
                'previous_decision':{'status':status, 'reason':note}}
    long_note = '请核对库存。' * 50
    rows = [row('unmarked', 'irrelevant', marked=False), row('legacy-approved', 'old approval', 'APPROVED')]
    rows.extend(row(str(i),'请减少数量') for i in range(30))
    rows.extend([row('unique1','需求依据不足'),row('unique2',long_note)])
    preview = _returned_preview(rows)
    assert len(preview) == 5
    assert len({r['material_code'] for r in preview}) == 5
    assert {r['reason'] for r in preview} == {'请减少数量','需求依据不足',long_note[:180]}
    long_row, = [r for r in preview if r['material_code'] == 'unique2']
    assert long_row['reason_truncated'] is True
    assert _returned_preview(rows[:2])[0]['reason'] == ''


def test_routing_full_lifecycle_snapshot_and_address_recovery(clients):
    planner,reviewer,admin,other=clients
    owner=planner.get(P+'/me').json()['user']; review_account=reviewer.get(P+'/me').json()['user']; admin_account=admin.get(P+'/me').json()['user']
    second=apply(admin,'/users',{'username':'second@example.invalid','password':DEMO_PASSWORD,'name':'Second',
                                'roles':['REVIEWER'],'warehouses':['UK_MAIN']})
    with SessionLocal.begin() as db:
        # A reviewer for another warehouse and a disabled reviewer both stay off the list.
        db.scalar(select(User).where(User.username=='spain')).roles=['REVIEWER']
        db.add(User(username='retired',name='Retired',password_hash='disabled',active=False,roles=['REVIEWER'],warehouses=['UK_MAIN']))
        # Even when the submitter holds review duties, their own submission is excluded.
        db.get(User,owner['id']).roles=['REVIEWER']
    batch,ver=current(planner)
    base='/versions/'+ver['id']; revision={'revision':ver['revision']}; key=uuid4().hex
    assert apply(planner,base+'/submit',revision,key)==apply(planner,base+'/submit',revision,key)
    submitted=deliveries('SUBMITTED')
    assert set(submitted)=={review_account['id'],second['id']}
    record=submitted[second['id']]
    assert record.state=='QUEUED' and record.destination=='second@example.invalid'
    assert record.id==hashlib.sha256(f"{record.event_id}/{second['id']}".encode()).hexdigest()
    assert submitted[review_account['id']].state=='WAITING_EMAIL' and submitted[review_account['id']].destination is None
    assert record.payload['version_no']==1 and record.payload['state']=='SUBMITTED' and record.payload['row_count']==len(ver['items'])
    assert record.payload['market']=='UK' and record.payload['plan_number']==batch['number']
    with SessionLocal.begin() as db:
        assert db.scalar(select(func.count()).select_from(WorkflowMail))==2
        assert db.get(NotificationEvent,record.event_id).payload['kind']=='SUBMITTED'
        u=db.get(User,review_account['id']); u.email='review@example.invalid'; refresh_recipient_email(db,u)
        db.get(Batch,batch['id']).title='Renamed after submission'
    submitted=deliveries('SUBMITTED')
    assert submitted[review_account['id']].state=='QUEUED' and submitted[review_account['id']].destination=='review@example.invalid'
    assert submitted[second['id']].payload['plan_title']==batch['title']
    claimed=apply(reviewer,base+'/claim',{'revision':reviewer.get(P+base).json()['revision']})
    assert set(deliveries('CLAIMED'))=={second['id']}
    first_approved=apply(reviewer,base+'/reviews',{'revision':claimed['revision'],'ids':[ver['items'][1]['id']],'decision':'APPROVED'})
    transferred=apply(reviewer,base+'/transfer',{'revision':first_approved['revision'],'reviewer_id':admin_account['id']})
    assert set(deliveries('TRANSFERRED'))=={admin_account['id']}
    handoff=deliveries('TRANSFERRED')[admin_account['id']].payload
    assert handoff['reviewed_count']==1 and handoff['pending_count']==len(ver['items'])-1
    marked=apply(admin,base+'/reviews',{'revision':transferred['revision'],'ids':[ver['items'][0]['id']],'decision':'REJECTED'})
    bounced=apply(admin,base+'/return',{'revision':marked['revision'],'reason':'Please review stock'})
    returned=deliveries('RETURNED')
    assert set(returned)=={owner['id']}
    item=returned[owner['id']]
    assert item.version_id==bounced['version_id'] and item.payload['version_no']==2 and item.payload['state']=='RETURNED'
    assert item.payload['reason']=='Please review stock' and item.payload['flagged_count']==1
    assert item.payload['reviewed_count']==2 and item.payload['pending_count']==len(ver['items'])-2
    assert item.payload['released_total']==0 and item.payload['reviewed_version_no']==1
    assert item.payload['returned_preview'][0]['material_code']==ver['items'][0]['input']['material_code']
    new='/versions/'+bounced['version_id']
    apply(planner,new+'/submit',{'revision':planner.get(P+new).json()['revision']})
    assert set(deliveries('RESUBMITTED'))=={admin_account['id']}
    assert deliveries('RESUBMITTED')[admin_account['id']].payload['version_no']==2


@pytest.mark.parametrize('outcome',['APPROVED','REJECTED'])
def test_final_whole_plan_goes_to_original_owner(clients,outcome):
    planner,reviewer,_,_=clients
    batch,ver=current(planner); path='/versions/'+ver['id']
    submitted=apply(planner,path+'/submit',{'revision':ver['revision']})
    claimed=apply(reviewer,path+'/claim',{'revision':submitted['revision']})
    revision=claimed['revision']
    if outcome=='REJECTED':
        reviewed=apply(reviewer,path+'/reviews',{'revision':revision,'ids':[ver['items'][0]['id']],'decision':'REJECTED'})
        revision=reviewed['revision']
    apply(reviewer,path+'/finalize',{'revision':revision,'outcome':outcome})
    final=deliveries(outcome)
    assert set(final)=={batch['owner']}
    snapshot=final[batch['owner']].payload
    assert snapshot['state']==outcome and snapshot['row_count']==len(ver['items'])
    assert snapshot['approved_count']==(len(ver['items']) if outcome=='APPROVED' else 0)
    assert snapshot['rejected_count']==(len(ver['items']) if outcome=='REJECTED' else 0)


def test_failed_plan_commit_produces_no_workflow_mail(clients,monkeypatch):
    planner,*_=clients
    batch,ver=current(planner)
    def fail_commit(session):
        raise RuntimeError('synthetic failed commit')
    with monkeypatch.context() as patch:
        patch.setattr(SessionLocal.class_,'commit',fail_commit)
        assert post(planner,'/versions/'+ver['id']+'/submit',{'revision':ver['revision']}).status_code==500
    assert not deliveries('SUBMITTED')
    with SessionLocal() as db:
        assert db.get(Batch,batch['id']).state=='DRAFT'


def test_two_rounds_mail_snapshots_and_smtp(clients, smtp, monkeypatch):
    planner, reviewer, admin, _ = clients
    monkeypatch.setenv('PLAN_REVIEW_PUBLIC_URL', 'https://plans.example.invalid/plan-review')
    monkeypatch.setenv('PLAN_REVIEW_SUPERVISOR_ACCOUNT', 'test_steward')
    monkeypatch.setenv('PLAN_REVIEW_SECOND_REVIEWER_ACCOUNT', 'test_reviewer')
    owner_id = planner.get(P+'/me').json()['user']['id']
    reviewer_id = reviewer.get(P+'/me').json()['user']['id']
    supervisor_id = admin.get(P+'/me').json()['user']['id']
    with SessionLocal.begin() as db:
        for person_id, name, address in [(owner_id, '小唐', 'planner@example.invalid'),
                                         (reviewer_id, '小李', None),
                                         (supervisor_id, '小赵', 'supervisor@example.invalid')]:
            person = db.get(User, person_id)
            person.name, person.email = name, address

    _, version = current(planner)
    base = '/versions/' + version['id']
    items = version['items']
    total = len(items)
    released = total - 2
    note = '现有库存或在途充足\n请核对下周到货的 12 件。'
    round_note = '请优先核对这两项，修改后再次提交。'
    submitted = apply(planner, base+'/submit', {'revision':version['revision'], 'recipient':reviewer_id})
    claimed = apply(reviewer, base+'/claim', {'revision':submitted['revision']})
    revision = claimed['revision']
    for selected, decision, reason in [(items[:released], 'APPROVED', ''),
                                       (items[released:released+1], 'REJECTED', note),
                                       (items[released+1:], 'REJECTED', '')]:
        reviewed = apply(reviewer, base+'/reviews', {'revision':revision, 'ids':[i['id'] for i in selected],
                                                      'decision':decision, 'reason':reason})
        revision = reviewed['revision']
    request = {'revision':revision, 'mode':'release_approved', 'reason':round_note}
    split = apply(reviewer, base+'/return', request, key='qa-split-mail')
    assert apply(reviewer, base+'/return', request, key='qa-split-mail') == split

    mails = deliveries('RELEASE_RETURN')
    assert set(mails) == {owner_id, supervisor_id}
    snapshot = mails[owner_id].payload
    assert (snapshot['reviewed_version_id'], snapshot['version_id']) == (version['id'], split['version_id'])
    assert (snapshot['reviewed_version_no'], snapshot['version_no']) == (1, 2)
    assert (snapshot['approved_count'], snapshot['flagged_count'], snapshot['released_total']) == (released, 2, released)
    assert (snapshot['row_count'], snapshot['reviewed_count'], snapshot['pending_count']) == (total, total, 0)
    assert snapshot['round_note'] == round_note
    expected_reasons = {items[-2]['input']['material_code']:note, items[-1]['input']['material_code']:''}
    assert {r['material_code']:r['reason'] for r in snapshot['returned_preview']} == expected_reasons
    supervisor = mails[supervisor_id].payload
    assert not supervisor.get('round_note') and not supervisor.get('returned_preview')

    # Advance the plan before the SMTP worker leases either split-result mail.
    # Delayed messages still describe the quantities and reasons of their own round.
    draft = '/versions/' + split['version_id']
    resubmit = apply(planner, draft+'/submit', {'revision':planner.get(P+draft).json()['revision']})
    assert set(deliveries('RESUBMITTED')) == {reviewer_id}
    second = apply(reviewer, draft+'/claim', {'revision':resubmit['revision']})
    apply(reviewer, draft+'/finalize', {'revision':second['revision'], 'outcome':'APPROVED'})
    final = deliveries('APPROVED')[owner_id].payload
    assert (final['approved_count'], final['released_total']) == (2, total)

    for _ in mails:
        message = reserve_one()
        assert message and message['kind'] == 'RELEASE_RETURN'
        sent, error = send_workflow_mail(message, lambda:mark_sending(message))
        assert settle(message, sent, error) == 'SENT'
    parsed = [BytesParser(policy=policy.default).parsebytes(raw) for raw in smtp.messages]
    assert {str(m['To']) for m in parsed} == {'planner@example.invalid', 'supervisor@example.invalid'}
    supervisor_mail, = [m for m in parsed if str(m['To']) == 'supervisor@example.invalid']
    for part in supervisor_mail.iter_parts():
        assert round_note not in part.get_content()
        assert all(code not in part.get_content() for code in expected_reasons)
    message, = [m for m in parsed if str(m['To']) == 'planner@example.invalid']
    plain, rich = message.iter_parts()
    assert [p.get_content_type() for p in (plain, rich)] == ['text/plain', 'text/html']
    for part in (plain, rich):
        content = part.get_content()
        assert all(code in content for code in expected_reasons)
        assert '现有库存或在途充足' in content and '请核对下周到货的 12 件。' in content
        assert round_note in content and '未填原因' in content
