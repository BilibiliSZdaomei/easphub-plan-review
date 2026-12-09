from datetime import datetime, timezone
from io import BytesIO

from openpyxl import load_workbook

from backend.jobs import run_job
from test_api import P, clients, current, post


def ok(response):
    assert response.status_code == 200, response.text[:300]
    return response.json()


def test_batch_operations_keep_their_order_on_one_clock_tick(clients, monkeypatch):
    from sqlalchemy import select
    from backend import db as model

    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2040, 1, 1, tzinfo=timezone.utc)

    batch, version = current(clients[0])
    monkeypatch.setattr(model, 'datetime', FrozenClock)
    actions = ['same tick edit', 'same tick handoff', 'same tick next reviewer']
    for group in (actions[:2], actions[2:]):
        with model.SessionLocal.begin() as db:
            planner = db.get(model.User, batch['owner'])
            for action in group:
                model.audit(db, planner, action, batch['warehouse'], batch['id'], version['id'])
    with model.SessionLocal() as db:
        events = list(db.scalars(select(model.Audit).where(model.Audit.action.in_(actions))
                                 .order_by(model.Audit.created_at)))
        assert [e.action for e in events] == actions
        assert len({e.created_at for e in events}) == len(actions)


def test_background_export_freezes_filtered_history_at_request_time(clients):
    planner, _, _, outsider = clients
    _, version = current(planner)
    base = '/versions/' + version['id']
    one, two = version['items'][:2]
    first_code = one['input']['material_code']
    other_code = two['input']['material_code']

    def edit(changes):
        revision = ok(planner.get(P + base))['revision']
        return ok(planner.patch(P + base + '/items', json={'revision': revision, 'changes': changes}))

    edit([{'id': one['id'], 'values': {'reason': '=first-audited-note'}},
          {'id': two['id'], 'values': {'reason': 'OTHER-MATERIAL-NOTE'}}])
    job = ok(post(planner, '/exports', {'version_id': version['id'], 'scope': 'filtered', 'q': first_code}))
    edit([{'id': one['id'], 'values': {'reason': 'LATER-AFTER-EXPORT'}}])
    run_job(job['id'])
    info = ok(planner.get(P + '/jobs/' + job['id']))
    assert info['state'] == 'DONE', info
    file = planner.get(info['download_url'])
    assert file.status_code == 200
    book = load_workbook(BytesIO(file.content), read_only=True)
    assert book.active==book.worksheets[0] and book.active.title not in ('操作流水','物料操作记录')
    assert book.sheetnames.index('操作流水')<book.sheetnames.index('物料操作记录')
    entries=book['操作流水'].values
    headers=next(entries)
    changes=[row for row in entries if row[headers.index('操作')]=='修改计划']
    assert len(changes)==1 and changes[0][headers.index('涉及行数')]==1
    assert changes[0][headers.index('物料号')]==first_code
    activities = [ws for ws in book if ws.title.startswith('物料操作') or '操作记录' in ws.title or '字段变更' in ws.title]
    assert activities, book.sheetnames
    cells = [c for sheet in activities for row in sheet.rows for c in row if c.value is not None]
    text = [str(c.value) for c in cells]
    assert first_code in text and any('=first-audited-note' in value for value in text)
    assert not any('LATER-AFTER-EXPORT' in value or 'OTHER-MATERIAL-NOTE' in value or value == other_code for value in text)
    assert all(c.data_type != 'f' for c in cells)
    book.close()

    # Downloading the same file again is a distinct operation, even for the same user and selection.
    assert planner.get(info['download_url']).status_code==200
    full_job=ok(post(planner,'/exports',{'version_id':version['id']}))
    run_job(full_job['id'])
    full=ok(planner.get(P+'/jobs/'+full_job['id']))
    assert full['state']=='DONE',full
    assert planner.get(full['download_url']).status_code==200
    audit_book=load_workbook(BytesIO(planner.get(P+base+'/material-trail.xlsx').content),read_only=True)
    assert audit_book.active.title=='操作流水'
    records=audit_book.active.values
    columns=next(records)
    downloads=[dict(zip(columns,row)) for row in records if row[columns.index('操作')]=='下载文件']
    assert [row['涉及行数'] for row in downloads]==[1,1,len(version['items'])]
    assert [row['导出范围'] for row in downloads]==['筛选结果','筛选结果','整单']
    assert len({row['事件编号'] for row in downloads})==3
    evidence=audit_book['物料操作记录'].values
    columns=next(evidence)
    last_id=downloads[-1]['事件编号']
    assert {row[columns.index('物料号')] for row in evidence if row[columns.index('事件编号')]==last_id}=={
        row['input']['material_code'] for row in version['items']}
    audit_book.close()

    latest = ok(planner.get(P + base + '/material-trail', params={'material_code': first_code}))
    assert any('LATER-AFTER-EXPORT' in str(event['changes']) for event in latest['items'])
    for endpoint in ('/material-trail', '/material-trail.xlsx'):
        assert outsider.get(P + base + endpoint, params={'material_code': first_code}).status_code == 403
        assert planner.get(P + base + endpoint, params={'handoff': 'unknown-handoff'}).status_code == 404
