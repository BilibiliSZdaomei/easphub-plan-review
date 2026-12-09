from sqlalchemy import select

from backend.db import Audit, SessionLocal, User
from test_api import P, clients, current, post


def test_person_lanes_follow_real_handoffs_and_versions(clients, monkeypatch):
    planner, reviewer, admin, other = clients
    source, _ = current(planner)
    batch = post(planner, '/batches/'+source['id']+'/copy', {}).json()
    path = '/versions/'+batch['current_id']
    flow = P+'/batches/'+batch['id']+'/workflow'
    reviewer_user = reviewer.get(P+'/me').json()['user']
    admin_user = admin.get(P+'/me').json()['user']
    monkeypatch.setenv('PLAN_REVIEW_SUPERVISOR_ACCOUNT', reviewer_user['id'])
    assert other.get(flow).status_code == 403
    assert reviewer.get(flow).status_code == 403

    def act(client, suffix, **body):
        revision = client.get(P+path).json()['revision']
        response = post(client, path+suffix, {'revision': revision, **body})
        assert response.status_code == 200, response.text
        return response.json()

    # A person notified on submission is distinct from the person who actually claims it.
    act(planner, '/submit', recipient=reviewer_user['id'])
    act(admin, '/claim')
    row = admin.get(P+path).json()['items'][0]
    act(admin, '/reviews', ids=[row['id']], decision='REJECTED')
    act(admin, '/transfer', reviewer_id=reviewer_user['id'])
    next_id = act(reviewer, '/return')['version_id']
    path = '/versions/'+next_id
    act(planner, '/submit', recipient='all')
    act(reviewer, '/claim')
    act(reviewer, '/finalize')
    with SessionLocal.begin() as db:
        db.get(User, reviewer_user['id']).name = '改名后的复审员'

    events = planner.get(flow).json()['items']
    assert [e['action'] for e in events] == [
        '复制为新计划', '提交复审', '领取复审', '转交复审', '退回修改', '提交复审', '领取复审', '完成终审']
    assert [e['at'] for e in events] == sorted(e['at'] for e in events)
    assert [e['seq'] for e in events] == [1,1,1,1,1,2,2,2]
    assert events[1]['target_id'] == reviewer_user['id'] and events[1]['target'] == reviewer_user['name']
    assert events[2]['actor_id'] == admin_user['id']
    assert events[3]['target_id'] == reviewer_user['id'] and events[3]['detail']['progress']['reviewed'] == 1
    assert events[4]['target_id'] == batch['owner'] and events[4]['detail']['next_seq'] == 2
    assert events[4]['detail']['selected_count'] == 1 and events[4]['actor'] == reviewer_user['name']
    assert 'target_id' not in events[5] and events[5]['detail']['notification_recipient'] == 'ALL'
    assert events[-1]['detail']['outcome'] == 'APPROVED'


def test_legacy_return_counts_and_batch_only_void(clients):
    planner, reviewer, _, _ = clients
    batch, draft = current(planner)
    batch_path = '/batches/'+batch['id']
    void = post(planner, batch_path+'/void', {'revision': draft['revision']})
    assert void.status_code == 200
    with SessionLocal.begin() as db:
        original = db.scalar(select(Audit).where(Audit.batch_id==batch['id'], Audit.action=='作废计划'))
        original.version_id = None
        for key, detail in [('omitted',{}), ('empty',{'ids':[]}), ('legacy',{'ids':'unknown'})]:
            db.add(Audit(id=key, user_id='no-longer-listed', batch_id=batch['id'], version_id=draft['id'],
                         action='退回修改', created_at='2000-01-01T00:00:00+00:00', detail=detail))
    events = {e['id']:e for e in planner.get(P+batch_path+'/workflow').json()['items']}
    assert events['empty']['detail']['selected_count'] == 0
    for key in ('omitted', 'legacy'):
        assert 'selected_count' not in events[key]['detail']
        assert events[key]['actor'] == '' and events[key]['actor_id'] == 'no-longer-listed'
    assert next(e for e in events.values() if e['action']=='作废计划')['version_id'] == draft['id']
    assert reviewer.get(P+batch_path+'/workflow').status_code == 403
