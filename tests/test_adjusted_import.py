from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from backend.adapters import parse_file
from backend.db import Job, SessionLocal
from backend.jobs import run_job
from backend.template_assets import WORKBOOK_TEMPLATES
from test_api import P, clients, claim, post
from test_data import csvfile, upload
from test_export_layout import export_bytes, workbook_bytes
from test_planner_reference import ok, setup_plan


def fifty_materials():
    template = load_workbook(WORKBOOK_TEMPLATES['v3'][0], read_only=True)
    book = Workbook()
    sheet = book.active
    sheet.title = '审核表'
    sheet.append(next(template.active.values))
    template.close()
    for row in range(2, 52):
        fields = {'A':f'QA-{row:03}', 'B':'支架', 'C':'车身件', 'E':'A', 'F':'A', 'H':18000, 'I':15000,
                  'J':15000, 'T':4, 'U':0, 'V':4, 'W':0, 'X':10, 'Y':2, 'Z':0.03, 'AA':50, 'AB':60}
        fields.update(dict.fromkeys('NOPQRS', 2))
        for col, value in fields.items():
            sheet[f'{col}{row}'] = value
    return workbook_bytes(book)


def test_export_adjust_45_returned_rows_then_review_and_release(clients):
    planner, reviewer, _, _ = clients
    path = setup_plan(planner)
    def state():
        return ok(planner.get(P+path, params={'page_size':100}))
    def commit(job, **params):
        draft = state()
        return post(planner, '/imports/'+job['id']+'/commit',
                    {'version_id':draft['id'], 'revision':draft['revision'], 'mode':'replace', **params})
    def submit():
        confirmation = ok(planner.get(P+path+'/confirmation'))
        ok(post(planner, path+'/submit', {'revision':state()['revision'], 'issue_hash':confirmation['issue_hash']}))

    ok(commit(upload(planner, 'plan', fifty_materials(), 'plan.xlsx')))
    submit()
    first = claim(reviewer, path)
    mats = state()['items']
    rejected = ok(post(reviewer, path+'/reviews',
                       {'revision':first['revision'], 'ids':[m['id'] for m in mats], 'decision':'REJECTED'}))
    returned = ok(post(reviewer, path+'/return', {'revision':rejected['revision']}))
    path = '/versions/'+returned['version_id']
    draft = state()
    book = load_workbook(BytesIO(export_bytes(planner, draft['id'])))
    sheet = book.active
    for row in range(2, 47):
        sheet[f'AO{row}'] = 0 if row==2 else 6
        sheet[f'AN{row}'] = sheet[f'AP{row}'] = '同意'
    job = upload(planner, 'plan', workbook_bytes(book), 'adjusted.xlsx')
    changes = job['adjusted_quantities']
    assert len(changes) == 45 and len(job['preview']) == 8
    assert changes[0] == {'row':2,'material_code':changes[0]['material_code'],'sea':'10','adjusted':'0'}
    assert changes[-1]['row'] == 46 and job['issues_total'] == 0
    # The returned workbook applies every revision. A stale partial selection must not silently win.
    response = commit(job, adjusted_sea_rows=[])
    assert response.status_code == 422 and '自动采用' in response.text
    assert commit(job, adjusted_sea_rows=[2, 80]).status_code == 422
    assert state()['revision'] == draft['revision']
    saved = ok(commit(job))
    assert saved['adopted_adjustments'] == 45
    expected = {row['input']['material_code']:'10' for row in draft['items']}
    expected.update({c['material_code']:c['adjusted'] for c in changes})
    rows = state()['items']
    assert len(rows)==50 and {r['input']['material_code']:r['input']['sea_plan_qty'] for r in rows}==expected
    assert all(r['input']['air_plan_qty']=='2' and not r['decision'] for r in rows)
    assert sum(r['input']['plan_source'].get('sea_column')=='调整后计划' for r in rows)==45
    exported = load_workbook(BytesIO(export_bytes(planner, draft['id'])), data_only=True, read_only=True)
    headers, *details = list(exported.active.values)
    assert {r[23] for r in details} == {10}
    assert {r[0]:str(r[40] if r[40] is not None else r[23]) for r in details} == expected
    assert '下单总数量' not in headers and '空运调整后数量' in headers
    assert {r[headers.index('空运计划')] for r in details} == {2}
    exported.close()
    submit()
    assigned = claim(reviewer, path)
    approved = ok(post(reviewer, path+'/reviews', {'revision':assigned['revision'],
                      'ids':[r['id'] for r in rows], 'decision':'APPROVED'}))
    ok(post(reviewer, path+'/finalize', {'revision':approved['revision']}))
    packing = planner.get(P+'/batches/'+draft['batch_id']+'/released.xlsx')
    assert packing.status_code==200
    released = load_workbook(BytesIO(packing.content), data_only=True, read_only=True)
    lines = list(released.active.values)[1:]
    assert {r[2]:str(r[4]) for r in lines} == expected and all(r[5]==2 for r in lines)
    released.close()


def test_cached_preview_compact_single_side_and_partial_choice(clients):
    planner, *_ = clients
    path = setup_plan(planner)
    def commit(job, **params):
        info = ok(planner.get(P+path))
        return post(planner, '/imports/'+job['id']+'/commit', {'version_id': info['id'], 'revision':info['revision'],
                                                               'mode':'update_quantities', **params})
    ok(commit(upload(planner,'plan',csvfile(['物料号,海运计划,空运计划','X,9,8','Y,3,4']))))
    content = csvfile(['Material number,Sea freight plan,Air freight plan,Revised plan','X,9,,0','Y,,4,6','Z,5,1,5.00'])
    job = upload(planner,'plan',content)
    with SessionLocal.begin() as db:
        cached = db.get(Job,job['id'])
        cached.result={k:v for k,v in cached.result.items() if k not in ('plan_adjustments_checked','adjusted_quantities')}
    preview=ok(planner.get(P+'/jobs/'+job['id']))
    assert [x['row'] for x in preview['adjusted_quantities']]==[2,3]
    assert commit(job, adjusted_sea_rows=[True]).status_code==422
    assert commit(job, adjusted_sea_rows=[2,2]).status_code==422
    ok(commit(job, adjusted_sea_rows=[2]))
    rows = [r['input'] for r in ok(planner.get(P+path))['items']]
    assert {r['material_code']:(r['sea_plan_qty'],r['air_plan_qty']) for r in rows} == {
        'X':('0','8'), 'Y':('3','4'), 'Z':('5','1')}


@pytest.mark.parametrize('bad', [-1, True, '错', '=1+2', '10%'])
def test_invalid_adjustment_names_the_cell(bad):
    book = Workbook()
    book.active.append(['物料号','海运计划','空运计划','调整后计划'])
    book.active.append(['X',4,None,bad])
    result = parse_file(workbook_bytes(book),'数量.xlsx','plan')
    issue, = result['issues']
    assert (issue['field'],issue['row'],issue['material_code']) == ('trial_sea_qty',2,'X')


def test_released_rows_do_not_ask_for_a_choice_or_change(clients):
    from test_api import ready
    planner, reviewer, *_ = clients
    batch, draft = ready(planner)
    path='/versions/'+draft['id']
    ok(post(planner,path+'/submit',{'revision':draft['revision']}))
    version=claim(reviewer,path)
    first, *remaining=version['items']
    approved=ok(post(reviewer,path+'/reviews',{'revision':version['revision'],'ids':[first['id']],'decision':'APPROVED'}))
    rejected=ok(post(reviewer,path+'/reviews',{'revision':approved['revision'],'ids':[r['id'] for r in remaining],'decision':'REJECTED'}))
    returned=ok(post(reviewer,path+'/return',{'revision':rejected['revision'],'mode':'release_approved'}))
    next_id=returned['version_id']
    draft=ok(planner.get(P+'/versions/'+next_id))
    locked=first['input']['material_code']
    editable=remaining[0]['input']['material_code']
    body=csvfile(['物料号,海运计划,空运计划,调整后计划',f'{locked},1,0,99',f'{editable},2,0,7'])
    uploaded=ok(planner.post(P+'/imports',files={'file':('change.csv',body)},data={
        'warehouse':'UK_MAIN','kind':'plan','version_id':next_id}))
    run_job(uploaded['id'])
    job=ok(planner.get(P+'/jobs/'+uploaded['id']))
    assert job['adjustments_released']==1 and [c['material_code'] for c in job['adjusted_quantities']]==[editable]
    saved=ok(post(planner,'/imports/'+job['id']+'/commit',{'version_id':next_id,'revision':draft['revision'],
                                                            'mode':'update_quantities','adjusted_sea_rows':[3]}))
    assert saved['skipped_released']==saved['adopted_adjustments']==1
    released=load_workbook(BytesIO(planner.get(P+'/batches/'+batch['id']+'/released.xlsx').content),read_only=True,data_only=True)
    line, = list(released.active.values)[1:]
    assert line[2]==locked and str(line[4])==str(first['input']['sea_plan_qty'])
    released.close()
