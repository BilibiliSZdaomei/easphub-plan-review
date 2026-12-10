from sqlalchemy import func, null, select

from backend.api import TABLE_WINDOW
from backend.db import Audit, SessionLocal, Version, backfill_row_counts
from test_api import P, claim, clients, post, ready


def ok(response):
    assert response.status_code == 200, response.text[:300]
    return response.json()


def test_backfill_existing_sheets_does_not_modify_the_version(clients):
    planner, _, _, _ = clients
    batch, draft = ready(planner)
    table = Version.__table__
    with SessionLocal.begin() as db:
        db.execute(table.update().where(table.c.id==draft['id']).values(row_counts=null()))
        backfill_row_counts(db.connection())
        stored = db.get(Version,draft['id'])
        assert stored.revision == draft['revision'] and stored.row_counts == draft['summary']
    assert ok(planner.get(P+'/batches/'+batch['id']))['summary'] == draft['summary']


def test_window_and_review_receipt_share_revision_and_whole_plan_counts(clients):
    planner, reviewer, _, outside = clients
    batch, draft = ready(planner)
    base = '/versions/' + draft['id']
    ok(post(planner, base + '/submit', {'revision': draft['revision']}))
    version = claim(reviewer, base)
    view = dict(filter='pending', sort_key='material_code', sort_direction='desc', page_size=1000)
    page = ok(post(reviewer, base + '/table?filter=pending&sort_key=material_code&sort_direction=desc&page_size=1000&window_size=2', {}))
    ids = page['page_ids']
    assert len(ids) == page['total'] > 2 and [r['id'] for r in page['items']] == ids[:2]
    window = dict(revision=version['revision'], ids=ids[-2:], positions=page['page_positions'][-2:])
    tail = ok(post(reviewer, base + '/table-rows', window))['items']
    assert [r['id'] for r in tail] == ids[-2:]
    assert ok(post(reviewer, base + '/table-rows', {**window,'ids':ids[-1:],'positions':window['positions'][-1:]}))['items'] == tail[-1:]
    assert post(outside, base + '/table-rows', window).status_code == 403
    assert post(reviewer, base + '/table-rows', {**window,'positions':window['positions'][::-1]}).status_code == 422
    assert post(reviewer, base + '/table-rows', {**window,'ids':[ids[0]]*(TABLE_WINDOW+1)}).status_code == 422

    body = dict(revision=version['revision'], ids=ids[:1], decision='REJECTED', table_view=view)
    rejected = ok(post(reviewer, base + '/reviews', body, 'review-window-test'))
    assert rejected['table']['total'] == len(ids)-1 and rejected['table']['summary']['rejected'] == 1
    assert post(reviewer, base + '/table-rows', window).status_code == 409
    again = ok(post(reviewer, base + '/reviews', body, 'review-window-test'))
    assert again['revision'] == rejected['revision']
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Audit.id)).where(Audit.version_id==draft['id'],Audit.action=='保存行复审')) == 1
    mixed = ok(post(reviewer, base + '/reviews', dict(revision=rejected['revision'], ids=ids,
                   decision='APPROVED', only_pending=True, table_view=view)))
    assert mixed['preserved'] == 1 and mixed['count'] == len(ids)-1
    assert not mixed['table']['items'] and mixed['table']['summary']['rejected'] == 1
    signed = ok(post(reviewer, base + '/reviews', dict(revision=mixed['revision'], ids=ids[:1],
                    decision='APPROVED', table_view=view)))
    counts = signed['table']['summary']
    assert counts['rejected'] == 0 and counts['reviewed'] == counts['total'] == len(ids)
    assert counts.get('review_approved',0) + counts.get('review_exception',0) == len(ids)
    assert signed['table']['undo'] and not signed['table']['redo']
    assert ok(reviewer.get(P+'/batches/'+batch['id']))['summary'] == counts
    undone = ok(post(reviewer, base+'/undo', {'revision':signed['revision']}))
    assert ok(reviewer.get(P+'/batches/'+batch['id']))['summary']['rejected'] == 1
    ok(post(reviewer, base+'/redo', {'revision':undone['revision']}))
    assert ok(reviewer.get(P+'/batches/'+batch['id']))['summary'] == counts
