from sqlalchemy import select

from backend.db import Audit, MaterialEvent, SessionLocal
from backend.material_capture import handoff_snapshot, material_key
from test_api import P, claim, clients, current, post, ready
from test_data import csvfile, upload


def events(batch, action):
    with SessionLocal() as db:
        return list(db.scalars(select(MaterialEvent).join(Audit).where(
            MaterialEvent.batch_id == batch['id'], Audit.action == action)))


def test_replacement_removal_undo_redo_and_idempotent_export_scope(clients):
    planner = clients[0]
    batch, ver = current(planner)
    path = '/versions/' + ver['id']
    present, removed = ver['items'][:2]
    code = present['input']['material_code']
    job = upload(planner, 'plan', csvfile(['物料号,海运计划,空运计划', code+',75,1']))
    params = {'revision':ver['revision'], 'version_id':ver['id']}
    url = '/imports/' + job['id'] + '/commit'
    result = post(planner, url, params, 'material-import')
    assert result.status_code == 200, result.text
    assert post(planner, url, params, 'material-import').json() == result.json()
    changed = {e.row_id:e for e in events(batch,'确认计划导入')}
    assert len(changed) == len(ver['items'])
    line = changed[present['id']]
    assert line.after['input.sea_plan_qty'] == '75'
    assert line.before['input.sea_plan_qty'] == present['input']['sea_plan_qty']
    assert line.material_key == material_key(code.swapcase()) and line.operation == 'updated'
    assert changed[removed['id']].operation == 'removed'
    assert changed[removed['id']].before['input.material_code'] == removed['input']['material_code']
    undone = post(planner, path+'/undo', {'revision':result.json()['revision']})
    assert undone.status_code == 200
    assert post(planner, path+'/redo', {'revision':undone.json()['revision']}).status_code == 200
    assert {e.row_id:e for e in events(batch,'撤销明细操作')}[removed['id']].operation == 'added'
    assert {e.row_id:e for e in events(batch,'重做明细操作')}[removed['id']].operation == 'removed'
    reply = post(planner, '/exports', {'version_id':ver['id'], 'scope':'filtered','q':code})
    assert reply.status_code == 200, reply.text
    assert [e.code for e in events(batch,'创建导出')] == [code]


def test_handoff_snapshot_and_mixed_return_do_not_relabel_approved_lines(clients):
    planner, reviewer, admin, _ = clients
    batch, ver = ready(planner)
    path = '/versions/' + ver['id']
    assert post(planner,path+'/submit',{'revision':ver['revision']}).status_code == 200
    claimed = claim(reviewer,path)
    approved, rejected = ver['items'][0], ver['items'][1:]
    saved = post(reviewer,path+'/reviews',{'ids':[approved['id']],'revision':claimed['revision'],'decision':'APPROVED'})
    admin_id = admin.get(P+'/me').json()['user']['id']
    handed = post(reviewer,path+'/transfer',{'reviewer_id':admin_id,'revision':saved.json()['revision']})
    assert handed.status_code == 200, handed.text
    refused = post(admin,path+'/reviews',{'revision':handed.json()['revision'],'ids':[r['id'] for r in rejected],
                                         'decision':'REJECTED','reason':'核对库存'})
    split = post(admin,path+'/return',{'revision':refused.json()['revision'],'mode':'release_approved'})
    assert split.status_code == 200, split.text
    signed = {e.row_id:handoff_snapshot(e) for e in events(batch,'转交复审')}
    assert len(signed) == len(ver['items'])
    assert signed[approved['id']]['decision']['reviewer_name'] == reviewer.get(P+'/me').json()['user']['name']
    assert signed[rejected[0]['id']]['decision'] is None
    assert signed[rejected[0]['id']]['input'] == rejected[0]['input']
    returned = events(batch,'退回修改')
    assert {e.row_id for e in returned} == {r['id'] for r in rejected}
    assert all(e.after['return_reason'] == '核对库存' for e in returned)
    assert [e.row_id for e in events(batch,'放行备料')] == [approved['id']]


def test_rolled_back_changes_leave_no_line_facts(clients, monkeypatch):
    planner = clients[0]
    batch, ver = current(planner)
    with monkeypatch.context() as patch:
        def fail_commit(session):
            raise RuntimeError('failure at commit')
        patch.setattr(SessionLocal.class_, 'commit', fail_commit)
        reply=planner.patch(P+'/versions/'+ver['id']+'/items',json={'revision':ver['revision'],
                            'changes':[{'id':ver['items'][0]['id'],'values':{'reason':'uncommitted'}}]})
        assert reply.status_code == 500
    assert not events(batch, '修改计划')
