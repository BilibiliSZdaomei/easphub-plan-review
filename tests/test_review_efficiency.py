from datetime import date, timedelta

from backend.review_efficiency import stats
from test_api import P, claim, clients, post, ready
from test_split_review import ok
from test_work_records import report


def test_review_clock_and_final_queue(clients):
    planner, first, admin, other = clients
    batch, draft = ready(planner)
    base = '/versions/' + draft['id']
    ids = [r['id'] for r in draft['items']]
    n = len(ids)
    ok(post(planner, base+'/submit', {'revision': draft['revision']}))
    revision = claim(first, base)['revision']

    def act(actor, path, **kwargs):
        nonlocal revision
        out = ok(post(actor, base+'/'+path, dict(revision=revision, **kwargs)))
        revision = out.get('revision', revision)
        return out

    def summary():
        return report(admin, 'combined', 'team', efficiency=True, include_detail=False)['efficiency']

    assert 'efficiency' not in report(planner)
    assert summary()['times']['first']['n'] == 0
    act(first, 'reviews', ids=ids[:1], decision='APPROVED',
        interaction=dict(mode='detail', active_ms=6500, load_ms=138))
    single = summary()
    assert single['total']['active'] == stats([6.5])
    assert single['total']['load']['mean'] == .138
    assert single['total']['reviewed'] == 1
    assert sum(g['measured'] for g in single['groups']['material']) == 1
    assert single['times']['claim']['n'] == single['times']['first']['n'] == 1
    act(first, 'undo')
    assert summary()['total']['active']['n'] == 0
    act(first, 'redo')
    assert summary()['total']['active'] == stats([6.5])
    act(first, 'transfer', reviewer_id=ok(admin.get(P+'/me'))['user']['id'])
    act(admin, 'reviews', ids=ids[:1], decision='REJECTED', reason='重新核实',
        interaction=dict(mode='quick', active_ms=50000))
    act(admin, 'reviews', ids=ids[:1], decision='APPROVED',
        interaction=dict(mode='detail', active_ms=3500, load_ms=62))
    act(admin, 'reviews', ids=ids[1:], decision='APPROVED',
        interaction=dict(mode='detail', active_ms=200000, load_ms=1000))
    out = summary()
    g = out['total']
    assert g['reviewed'] == g['lines'] == g['lag']['n'] == n
    assert g['active'] == {'mean':5,'median':5,'p90':6.5,'n':2}
    assert g['examples'][0]['edits'] == 3 and g['examples'][0]['sample'] == 10
    assert g['revised'] == g['measured'] == 1
    assert g['bulk'] == n-1 and g['load']['mean'] == .1
    assert out['transfers']['n'] == 1 and out['times']['close']['n'] == 0
    detail = report(admin,'combined','team',efficiency=True,focus='revised')['efficiency']['detail']
    row, = detail['rows']
    assert row['handoff'] and row['edits'] == 3 and detail['total'] == 1
    assert row['signals'] and detail['signals']
    assert report(first,'reviewer',efficiency=True,focus='revised')['efficiency']['detail']['total'] == 0
    assert report(first, 'reviewer', efficiency=True)['efficiency']['total']['active'] == stats([6.5])
    assert not report(first,'reviewer')['ready']
    assert not report(other,efficiency=True)['efficiency']['rounds']
    for who, role in ((planner,'planner'), (admin,'reviewer')):
        row, = report(who,role)['ready']
        assert row['batch'] == batch['id'] and row['size'] == n and row['since']
    previous = (date.today()-timedelta(days=2)).isoformat()
    prior = report(planner,start=previous,end=previous,efficiency=True)
    assert prior['ready'] and not prior['efficiency']['rounds']
    act(admin, 'undo')
    assert not report(planner)['ready']
    act(admin, 'redo')
    assert report(planner)['ready']
    act(admin, 'finalize')
    assert not report(planner)['ready']
    assert summary()['times']['close']['n'] == 1


def test_automatic_lines_and_legacy_actions_are_not_stopwatches(clients):
    planner, reviewer, admin, _ = clients
    _, draft = ready(planner)
    path = '/versions/' + draft['id']
    ok(post(planner, path+'/submit', {'revision': draft['revision']}))
    claimed = claim(reviewer, path)
    ids = [r['id'] for r in draft['items'] if r['approval_status']=='EXCEPTION_APPROVED']
    assert 0 < len(ids) < len(draft['items'])
    signed = ok(post(reviewer,path+'/reviews',dict(revision=claimed['revision'],ids=ids,decision='APPROVED')))
    ok(post(reviewer,path+'/finalize',dict(revision=signed['revision'])))
    out = report(admin,'combined','team',efficiency=True)['efficiency']
    g = out['total']
    assert g['active']['n'] == g['load']['n'] == 0
    assert g['lag']['n'] == g['exceptions'] == len(ids)
    assert g['automatic'] == len(draft['items'])-len(ids)
    assert g['reviewed'] == len(draft['items']) and not g['revised']
    detail = report(planner,efficiency=True,focus='exceptions',page=2)['efficiency']['detail']
    assert detail['total'] == len(ids)
    assert detail['page'] == min(detail['pages'], 2)
    assert all(row['status'] == 'EXCEPTION_APPROVED' for row in detail['rows'])


def test_stats_ignores_missing_observations_not_zero():
    assert stats([None]) == dict(n=0,median=None,p90=None,mean=None)
    assert stats([*range(10),None]) == dict(n=10,median=4.5,p90=8,mean=4.5)
