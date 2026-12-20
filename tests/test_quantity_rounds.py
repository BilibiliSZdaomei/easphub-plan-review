"""Round trips exercise planner, reviewer, xlsx caches and actual order authorization."""
from io import BytesIO

from openpyxl import load_workbook

from test_api import clients, claim, P, post
from test_export_layout import export_bytes, workbook_bytes
from test_optimization import bound
from test_order_execution import excel, order, split
from test_planner_reference import ok


def table(user, path):
    return {r['input']['material_code']: r for r in ok(post(user, path + '/table?page_size=100', {}))['items']}


def amounts(row):
    t = row['table_values']
    return [t[k] for k in ('sea_plan_qty', 'air_plan_qty', 'adjusted_plan', 'adjusted_air', 'order_total')]


def submit(planner, reviewer, path):
    report = ok(planner.get(P + path + '/confirmation'))
    current = ok(planner.get(P + path))
    ok(post(planner, path + '/submit', dict(revision=current['revision'], issue_hash=report['issue_hash'])))
    return claim(reviewer, path)


def review(user, path, ids, action, **opts):
    return ok(post(user, path + '/reviews', dict(revision=ok(user.get(P + path))['revision'],
                  ids=ids, decision=action, air_confirmed=True, reason='核对', **opts)))


def patch(p, path, rid, **values):
    rev = ok(p.get(P + path))['revision']
    return p.patch(P + path + '/items', json=dict(revision=rev, changes=[dict(id=rid, values=values)]))


def sheet_rows(sheet):
    return {row[0].value: row for row in list(sheet.rows)[1:]}


def test_two_split_releases_two_reimports_and_order_registration(clients):
    p, r = clients[:2]
    url, original, draft = split(p, r)
    path = '/versions/' + draft
    info = ok(p.get(P + path))
    edit = load_workbook(BytesIO(export_bytes(p, draft)))
    ws = edit.active
    assert '下单总数量' not in [c.value for c in ws[1]]
    cells = sheet_rows(ws)
    assert len(cells) == 5
    for row in cells.values():
        assert row[27].value == 10 and row[42].value is None
        row[42].value, row[43].value = 6, 2
    job = bound(p, info, workbook_bytes(edit), 'changes.xlsx')
    body = dict(version_id=draft, revision=info['revision'], mode='replace')
    preview = ok(post(p, job + '/impact', body))
    assert preview['after']['sea'] == {'pcs':'30'} and preview['after']['air'] == {'pcs':'10'}
    assert preview['effective_preview'][0]['sea'] == '6'
    assert ok(post(p, job + '/commit', body))['adopted_adjustments'] == 5
    submit(p, r, path)
    rows = table(r, path)
    assert all(amounts(x) == ['10','0','6','2','8'] for x in rows.values())
    assert all(x['table_values']['future_qty'] == '8' for x in rows.values())
    assert ok(post(r, path+'/table', {'sea_plan_qty':{'values':['10']}}))['total'] == 5
    assert ok(post(r, path+'/table', {'adjusted_plan':{'values':['6']}}))['total'] == 5
    ids = {code:x['id'] for code,x in rows.items()}
    review(r, path, [ids['000045']], 'APPROVED')
    review(r, path, [ids['000046']], 'REJECTED', adjusted_plan=4, adjusted_air=0)
    done = review(r, path, [ids[c] for c in ('000047','000048','000049')], 'REJECTED')
    ret = ok(post(r, path + '/return', dict(revision=done['revision'], mode='release_approved')))
    third = '/versions/' + ret['version_id']
    next_draft = ok(p.get(P + third))
    assert len(next_draft['items']) == 4
    code = '000046'
    planner_row = table(p, third)[code]
    assert amounts(planner_row) == ['10','0','6','2','8']
    detail = ok(p.get(P + third + '/items/' + planner_row['id']))
    assert detail['previous_decision']['adjusted_plan'] == '4'
    assert planner_row['quantity_revision']['history'] == [[1,'10','0'],[2,'6','2']]
    old = export_bytes(p, next_draft['id'])
    book = load_workbook(BytesIO(old), data_only=True)
    line = sheet_rows(book.active)[code]
    assert [line[i].value for i in (27,28,30,42,43)] == [10,0,8,6,2]
    book.close()
    book = load_workbook(BytesIO(old))
    values = sheet_rows(book.active)
    line = values[code]
    assert line[44].data_type == 'f'
    row_num = line[0].row
    assert f'IF(AQ{row_num}="",6,AQ{row_num})+IF(AR{row_num}="",2,AR{row_num})' in line[44].value
    assert 'AQ'+str(row_num) in book['计划审核结果'][f'C{row_num}'].value
    line[42].value, line[43].value = 4, 0
    values['000047'][42].value = values['000047'][43].value = None
    values['000048'][42].value = 10
    job = bound(p, next_draft, workbook_bytes(book), 'third.xlsx')
    body = dict(version_id=next_draft['id'], revision=next_draft['revision'])
    data = ok(post(p, job + '/impact', body))
    assert data['after']['sea'] == {'pcs':'26'} and data['after']['air'] == {'pcs':'6'}
    ok(post(p, job + '/commit', body))
    third_rows = table(p, third)
    assert amounts(third_rows[code]) == ['10','0','4','0','4']
    assert amounts(third_rows['000047']) == ['10','0','6','2','8']
    assert amounts(third_rows['000048']) == ['10','0','10','2','12']
    submit(p, r, third)
    last = table(r, third)
    assert amounts(last[code]) == amounts(third_rows[code])
    assert last[code]['table_values']['future_qty'] == '4'
    exported = load_workbook(BytesIO(export_bytes(r, next_draft["id"])), data_only=True)
    cancelled = sheet_rows(exported.active)[code]
    assert [cancelled[i].value for i in (27,28,42,43)] == [10,0,4,0]
    exported.close()
    assert amounts(table(r, path)[code]) == ['10','0','6','2','8']
    for item in last.values():
        approved = review(r, third, [item['id']], 'APPROVED')
    ok(post(r, third + '/finalize', dict(revision=approved['revision'])))
    report = ok(p.get(P + url + '/orders'))
    pending = excel(p, url, report['totals']['stamp'])
    expected = {'000045':(2,6,2), code:(3,4,0), '000047':(3,6,2), '000048':(3,10,2), '000049':(3,6,2)}
    assert len(pending) == 50 and all(pending[k] == v for k,v in expected.items())
    released = load_workbook(BytesIO(p.get(P + url + '/released.xlsx').content), data_only=True)
    packed = {v[2]:v[4:6] for v in list(released.active.values)[1:]}
    released.close()
    assert len(packed) == 50 and all(packed[k] == v[1:] for k,v in pending.items())
    line = next(row for row in report['rows'] if row['code'] == code)
    entry = dict(id=line['id'], sea='4', air='0')
    assert post(p, url + '/orders', order(next_draft['id'], 0, [dict(entry,sea='6')])).status_code in (409,422)
    ok(post(p, url + '/orders', order(next_draft['id'], 0, [entry])))
    fresh = ok(p.get(P + url + '/orders'))
    assert code not in excel(p, url, fresh['totals']['stamp'])


def test_returned_edit_restore_undo_and_legacy_column(clients):
    p,r = clients[:2]
    url, original, draft = split(p,r)
    path = '/versions/' + draft
    code = '000045'
    row_id = table(p,path)[code]['id']
    for value in ('-1', '3%', 'X', '', True):
        assert patch(p, path, row_id, adjusted_plan=value).status_code == 422
    ok(patch(p, path, row_id, adjusted_plan=6, adjusted_air=2))
    info = ok(p.get(P + path))
    released = ''.join(f'{i:06d},10,0,123\n' for i in range(10))
    file = ('物料号,海运计划,空运计划,调整后计划\n' + released + '000045,10,0,0\n').encode('utf-8-sig')
    job = bound(p, info, file, 'legacy.csv')
    data = dict(version_id=draft, revision=info['revision'], mode='update_quantities')
    preview = ok(post(p, job+'/impact', data))
    assert preview['effective_preview'] == [{'code':'000045','sea':'0','air':'2'}]
    after = ok(post(p,job+'/commit',data))
    assert after['skipped_released'] == 10
    assert amounts(table(p,path)[code]) == ['10','0','0','2','2']
    saved = ok(patch(p, path, row_id, adjusted_plan=None))
    assert amounts(table(p,path)[code]) == ['10','0',None,'2','12']
    ok(post(p,path+'/undo',dict(revision=saved['revision'])))
    assert amounts(table(p,path)[code]) == ['10','0','0','2','2']
    ok(post(p,path+'/redo',dict(revision=ok(p.get(P+path))['revision'])))
    assert amounts(table(p,path)[code]) == ['10','0',None,'2','12']


def test_legacy_rounds_and_revision_only_workbook(clients):
    """Simulate previously persisted rows without the new quantity metadata."""
    from copy import deepcopy
    from openpyxl import Workbook
    from backend.db import SessionLocal, Version

    p,r = clients[:2]
    _,first,second = split(p,r)
    path = '/versions/' + second
    code = '000045'
    rid = table(p,path)[code]['id']
    ok(patch(p, path, rid, sea_plan_qty='6', air_plan_qty='2'))
    submit(p,r,path)
    review(r, path, [rid], 'REJECTED', adjusted_plan=4, adjusted_air=0)
    done = review(r, path, [line['id'] for k,line in table(r,path).items() if k != code], 'REJECTED')
    ret = ok(post(r, path+'/return', {'revision':done['revision']}))
    draft = '/versions/'+ret['version_id']
    with SessionLocal.begin() as store:
        for vid in (first,second,ret['version_id']):
            v = store.get(Version,vid)
            old = deepcopy(v.items)
            for item in old:
                item.pop('quantity_revision',None)
            v.items = old
    assert amounts(table(r,path)[code]) == ['10','0','6','2','8']
    assert amounts(table(p,draft)[code]) == ['10','0','6','2','8']
    with SessionLocal() as store:
        assert 'quantity_revision' not in store.get(Version,second).items[0]
    doc = Workbook()
    doc.active.append(['物料号','海运调整后数量','空运调整后数量'])
    doc.active.append([code, '5', None])
    doc.active.append(['000046', None, '1'])
    doc.active.append(['000047', None, None])
    fresh = ok(p.get(P+draft))
    job = bound(p,fresh,workbook_bytes(doc),'revisions.xlsx')
    body = dict(version_id=fresh['id'],revision=fresh['revision'],mode='update_quantities')
    preview = ok(post(p, job+'/impact',body))
    assert preview['carried'] == 2
    assert not preview['absent'] and preview['blank'] == {'sea_plan_qty': 2, 'air_plan_qty': 2}
    assert preview['effective_preview'][-1] == {'code':'000047','sea':'10','air':'0'}
    saved = ok(post(p, job+'/commit',body))
    assert saved['adopted_adjustments'] == 2
    assert amounts(table(p,draft)[code]) == ['10','0','5','2','7']
    assert amounts(table(p,draft)['000046']) == ['10','0',None,'1','11']
    assert post(p,job+'/commit',body).status_code in (409,422)
    submit(p,r,draft)
    assert amounts(table(r,draft)[code]) == ['10','0','5','2','7']
    assert amounts(table(r,path)[code]) == ['10','0','6','2','8']


def test_return_with_v4_trend_column_and_legacy_revision(clients):
    p, r = clients[:2]
    _, _, vid = split(p, r)
    path = '/versions/' + vid
    draft = ok(p.get(P + path))
    doc = load_workbook(BytesIO(export_bytes(p, vid)))
    ws = doc.active
    # V4-1217 places sea/air in AB/AC and the original single revision column in AQ.
    ws.delete_cols(44)
    ws['AQ1'] = '调整后计划'
    assert ws['N1'].value == '销量趋势' and ws['AD1'].value == '是否可以空运'
    assert [ws[k].value for k in ('AB1','AC1','AQ1')] == ['海运计划','空运计划','调整后计划']
    row = sheet_rows(ws)['000045'][0].row
    ws[f'N{row}'] = '上升'
    ws[f'AD{row}'] = '是'
    ws[f'AQ{row}'] = 7
    job = bound(p, draft, workbook_bytes(doc), 'v4-trend.xlsx')
    body = dict(version_id=vid, revision=draft['revision'], mode='replace')
    assert ok(post(p, job+'/commit',body))['adopted_adjustments'] == 1
    submit(p, r, path)
    result = table(r, path)['000045']
    assert amounts(result) == ['10','0','7',None,'7']
    detail = ok(r.get(P + path + '/items/' + result['id']))
    assert len(detail['input']['month_labels']) == 6
    assert '销量趋势' not in detail['input']['month_labels']


def test_ignore_reviewer_suggestion_across_three_returns_and_reimports(clients):
    p,r = clients[:2]
    url, _, vid = split(p,r)
    current = '/versions/'+vid
    sample = '000045'
    for mode in ('nochange','xlsx'):
        info = ok(p.get(P + current))
        if mode == 'xlsx':
            doc = export_bytes(p, info['id'])
            job = bound(p, info, doc, 'unchanged.xlsx')
            ok(post(p,job+'/commit',dict(version_id=info['id'],revision=info['revision'])))
        submit(p,r,current)
        rows = table(r,current)
        assert amounts(rows[sample]) == ['10','0',None,None,'10']
        review(r,current,[rows[sample]['id']],'REJECTED',adjusted_plan=6)
        decisions = review(r,current,[row['id'] for k,row in rows.items() if k != sample],'REJECTED')
        back = ok(post(r,current+'/return',{'revision':decisions['revision']}))
        current = '/versions/'+back['version_id']
        assert amounts(table(p,current)[sample]) == ['10','0',None,None,'10']
    submit(p,r,current)
    rows = table(r,current)
    done = review(r,current,[row['id'] for row in rows.values()],'APPROVED')
    ok(post(r,current+'/finalize',{'revision':done['revision']}))
    state = ok(p.get(P+url+'/orders'))
    assert excel(p,url,state['totals']['stamp'])[sample] == (4,10,0)
