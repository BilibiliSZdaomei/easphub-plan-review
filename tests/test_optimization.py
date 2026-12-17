"""Acceptance scenarios for the December workflow, with synthetic materials only."""
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as ET
import pytest
from openpyxl import load_workbook
from backend import v4
from backend.jobs import run_job
from backend.template_assets import dated_v3_template
from test_template_1217 import download_1217
from backend.exporting import export_workbook
from backend.rules import calculate
from test_api import clients, claim, post, P
from test_1130_workbooks import input_book
from test_planner_reference import ok
from test_v4_1211 import case, create_v4_draft


@pytest.mark.parametrize('lang', ['zh','en'])
@pytest.mark.parametrize('revision,floor', [(v4.FIRST_REVISION,1), (v4.ZERO_REVISION,0), (v4.REVISION,0)])
def test_threshold_template_and_frozen_export(lang, revision, floor):
    row, rule = case(replacement_target=0,sales_target=0,sea_plan_qty=0)
    rule.package['v4_revision']=revision
    row['result']=calculate(row['input'],rule.package)
    assert row['result']['lower']==str(floor)
    render = download_1217 if revision == v4.REVISION else dated_v3_template
    content = render('2026-12', lang, rule.package)
    book = load_workbook(BytesIO(content), read_only=True)
    try:
        labels, first = book['审核表'].iter_rows(max_row=2)
        automated = {title.column_letter for title, cell in zip(labels, first) if cell.data_type == 'f'}
        assert len(automated) == (17 if revision == v4.REVISION else 15)
        for title, cell in zip(labels, first):
            assert (title.fill.fgColor.value == 'FF245D89') == (cell.data_type == 'f'), title.coordinate
            if cell.data_type == 'f':
                assert cell.fill.patternType == 'solid' and cell.fill.fgColor.value == 'FFE2F1FF'
        if revision == v4.REVISION:
            assert all(key in automated for key in ('K', 'N', 'AD', 'AS'))
            assert book['说明']['A5'].value == '原版说明最后一行'
        else:
            assert 'AQ' in automated and 'AQ' in book['填写说明']['B5'].value
    finally:
        book.close()
    with ZipFile(BytesIO(content)) as archive:
        xml=archive.read('xl/worksheets/sheet1.xml').decode()
        guide=archive.read('xl/worksheets/sheet2.xml').decode()
        if revision != v4.REVISION:
            assert ('V4-' + revision[5:].replace('-', '')) in guide and 'V4-1130' not in guide
        else:
            assert '分类计算' not in xml and '#REF!' not in xml
        assert xml.count(f'MAX({floor},ROUND(')>=2000
        assert all(title in xml for title in ('海运调整后数量', '空运调整后数量', '调整后是否同意', '计划备注'))
        for obsolete in ('下单总数量', 'Total order quantity', 'is the total'):
            assert obsolete not in xml + guide
        if lang == 'en':
            assert all(title in xml for title in ('Revised sea quantity', 'Revised air quantity'))
        sea, air, revised_sea, revised_air, advice = (
            ('AB','AC','AQ','AR','AS') if revision == v4.REVISION else ('AA','AB','AO','AP','AQ'))
        for original, revised in ((sea, revised_sea), (air, revised_air)):
            assert f'IF(${revised}2001="",${original}2001,${revised}2001)' in xml
        assert f'${advice}2001' not in xml
        comments = ET.fromstring(archive.read('xl/comments/comment1.xml'))
        notes = {note.get('ref'): ''.join(note.itertext()) for note in comments.findall('.//{*}comment')}
        assert len(notes) == (46 if revision == v4.REVISION else 44)
        if lang == 'en':
            assert [k for k, v in notes.items() if v.startswith('Original sea quantity')] == [sea + '1']
            assert [k for k, v in notes.items() if v.startswith('Original air quantity')] == [air + '1']
            assert notes[advice+'1'].startswith('Calculated advice')
        assert f'MAX({1-floor},ROUND(' not in xml
    data=export_workbook({'items':[row],'metadata':{'版本状态':'DRAFT'},'rule_package':rule.package,'lang':lang})
    for cached in (False, True):
        book=load_workbook(BytesIO(data),read_only=True,data_only=cached)
        lower=book.active['AJ2' if revision == v4.REVISION else 'AH2'].value
        formula=book['计划审核结果']['G2'].value
        book.close()
        if cached:
            assert lower==floor
        else:
            assert 'G2' in lower and f'MAX({floor},' in formula


def test_only_automatic_rates_and_targets_are_blue_in_a_mixed_export(tmp_path):
    import hashlib
    first, rule = case(replacement_rate=0.01)
    second, _ = case(material_code='other', replacement_rate=0.01)
    sales = {'rounding':'nearest', 'months':4, 'window':'3m'}
    first['result']['master_basis'] = {
        'master_fields':['replacement_rate'],
        'targets':{'sales_target':sales, 'replacement_target':{'rounding':'nearest', 'months':2}},
    }
    second['result']['master_basis'] = {'master_fields':[], 'targets':{'sales_target':sales}}
    data = export_workbook({'items':[first, second], 'metadata':{'版本状态':'DRAFT'}, 'rule_package':rule.package})
    book = load_workbook(BytesIO(data))
    try:
        sheet = book.active
        for key in ('Y','Z'):
            assert sheet[key+'1'].fill.fgColor != sheet['N1'].fill.fgColor
            assert sheet[key+'2'].data_type == 'f' and sheet[key+'2'].fill.fgColor == sheet['N2'].fill.fgColor
            assert sheet[key+'3'].data_type == 'n' and sheet[key+'3'].fill.fgColor != sheet['N3'].fill.fgColor
        assert sheet['AA1'].fill.fgColor == sheet['N1'].fill.fgColor
        assert sheet['AA3'].data_type == 'f' and sheet['AA3'].fill.fgColor == sheet['N3'].fill.fgColor
    finally:
        book.close()

    # With a previous export as the layout, a blue first row must not make all subsequent inputs blue.
    source = tmp_path / ('b'*32 + '.xlsx')
    source.write_bytes(data)
    layout = {'file_id':source.name, 'sha256':hashlib.sha256(data).hexdigest(), 'sheet':'审核表', 'format':'v4'}
    second['result'].pop('master_basis')
    again = export_workbook({'items':[first, second], 'metadata':{'版本状态':'DRAFT'},
                             'rule_package':rule.package, 'layout':layout}, files=tmp_path)
    book = load_workbook(BytesIO(again))
    try:
        sheet = book.active
        for key in ('Y','Z','AA'):
            assert sheet[key+'1'].fill.fgColor != sheet['N1'].fill.fgColor
            assert sheet[key+'2'].fill.fgColor == sheet['N2'].fill.fgColor
            assert sheet[key+'3'].fill.fgColor != sheet['N3'].fill.fgColor
    finally:
        book.close()


def fifty(pkg):
    book=load_workbook(BytesIO(input_book(pkg)))
    s=book.active
    advice = next(c.column_letter for c in s[1] if c.value == '调整后是否同意')
    for i in range(50):
        n=i+2
        s[advice+str(n)]='同意'
        for col in range(14,20):
            s.cell(n,col,1)
        for col,value in dict(A=f'{i:06d}',B='普通部件',F='A',H=12000,I=5000,T=0,U=1,V=0,W=0,
                              X=0.01,Y=6,Z=8,AA=6 if i<42 else 10,AB=0,AN='同意').items():
            s[col+str(n)]=value
    buf=BytesIO()
    book.save(buf)
    book.close()
    return buf.getvalue()


def bound(c,draft,content,file):
    j=ok(c.post(P+'/imports',files={'file':(file,content)},data={
        'warehouse':'UK_MAIN','kind':'plan','version_id':draft['id']}))
    run_job(j['id'])
    return '/imports/'+j['id']


def test_split_fifty_review_then_five(clients):
    p,r,_,other=clients
    pkg,batch,path=create_v4_draft(p)
    draft=ok(p.get(P+path))
    j=bound(p,draft,fifty(pkg),'fifty.xlsx')
    spec=dict(version_id=draft['id'],revision=draft['revision'],mode='replace')
    preview=ok(post(p,j+'/impact',spec))
    assert preview['before']['rows']==0 and len(preview['added'])==50 and preview['after']['sea']=={'pcs':'332'}
    assert not ok(p.get(P+path))['items']
    assert post(other,j+'/impact',spec).status_code in (403,404)
    saved=ok(post(p,j+'/commit',spec))
    assert post(p,j+'/commit',spec).status_code==409
    check=ok(p.get(P+path+'/confirmation'))
    assert check['total']==check['quantities']['rows']==50
    assert ok(p.get(P+path,params={'page_size':5}))['total']==50
    body={'revision':saved['revision']}
    assert check['pool_hash']
    assert post(p,path+'/submit',{**body,'recipient':'all','pool_hash':'stale'}).status_code==409
    ok(post(p,path+'/submit',body))
    assert post(p,path+'/submit',body).status_code==409
    rev=claim(r,path)['revision']
    rows=ok(r.get(P+path,params={'page_size':100}))['items']
    rows.sort(key=lambda x:x['input']['material_code'])
    assert all(not x['decision'] for x in rows)
    item=P+path+'/items/'+rows[0]['id']
    assert 'quantity_context' not in ok(r.get(item))
    assert ok(r.get(item+'?with_context=true'))['quantity_context']['unit']=='pcs'
    assert other.get(item+'?with_context=true').status_code in (403,404)
    ids=[x['id'] for x in rows]
    def decide(selected,decision='APPROVED',**more):
        nonlocal rev
        result=ok(post(r,path+'/reviews',dict(revision=rev,ids=selected,decision=decision,**more)))
        rev=result['revision']
    decide(ids[:7])
    q=ok(post(r,path+'/review-summary',dict(ids=ids[:30],only_pending=True)))
    assert (q['count'],q['preserved'],q['exception_count'])==(23,7,0)
    decide(ids[:30])
    decide(ids[30:42])
    decide(ids[42:43],adjusted_plan='6')
    decide(ids[43:45])
    decide(ids[45:46],'REJECTED',adjusted_plan='6',reason='请核对海运量')
    decide(ids[46:],'REJECTED')
    report=ok(r.get(P+path+'/confirmation?stage=finalize'))
    assert report['approval_blocked'] and report['reviewed_exception']==3
    assert report['approved_checks']['unexplained']==3
    assert report['approved_quantities']['rows']==45 and report['returned_quantities']['rows']==5
    assert report['approved_quantities']['sea']=={'pcs':'282'}
    assert post(r,path+'/finalize',{'revision':rev}).status_code in (409,422)
    args=dict(revision=rev,mode='release_approved')
    result=ok(post(r,path+'/return',args,key='round-one'))
    assert ok(post(r,path+'/return',args,key='round-one'))==result
    next_path='/versions/'+result['version_id']
    pending=ok(p.get(P+next_path))
    assert len(pending['items'])==5
    diff=P+next_path+'/responses'
    comp=ok(p.get(diff,params={'revision':pending['revision']}))
    assert comp['counts']=={'unanswered':5,'released':45}
    assert comp['items'][0]['trial']=='6'
    assert other.get(diff,params={'revision':pending['revision']}).status_code in (403,404)
    url=P+'/batches/'+batch['id']
    assert other.get(url+'/release-summary').status_code in (403,404)
    assert ok(p.get(url+'/release-summary'))['total']['rows']==45
    payload='物料号,海运计划,空运计划\n'+''.join(f'{i:06d},6,0\n' for i in range(50))
    j=bound(p,pending,payload.encode('utf-8-sig'),'revision.csv')
    spec=dict(version_id=pending['id'],revision=pending['revision'],mode='update_quantities')
    impact=ok(post(p,j+'/impact',spec))
    assert (impact['skipped'],impact['updated'],impact['delta']['sea'])==(45,5,{'pcs':'-20'})
    saved=ok(post(p,j+'/commit',spec))
    assert ok(p.get(diff,params={'revision':saved['revision']}))['counts']['quantity']==5
    assert p.get(diff,params={'revision':pending['revision']}).status_code==409
    ok(post(p,next_path+'/submit',{'revision':saved['revision']}))
    signed=claim(r,next_path)
    ok(post(r,next_path+'/finalize',{'revision':signed['revision']}))
    summary=ok(p.get(url+'/release-summary'))
    assert summary['total']['sea']=={'pcs':'312'} and [x['rows'] for x in summary['rounds']]==[45,5]
    def export(ident):
        book=load_workbook(BytesIO(p.get(url+'/released.xlsx',params={'version_id':ident}).content),data_only=True)
        values=list(book.active.values)[1:]
        assert '核对范围' in book.sheetnames
        book.close()
        return values
    one=export(draft['id'])
    two=export(pending['id'])
    assert len(one)==45 and len(two)==5 and one==export(draft['id'])
    report=ok(p.get(P+'/work-records',params={'metric':'without_reason','clock':'plan','start':'2026-12-01','end':'2026-12-31'}))
    first=next(plan for plan in report['first_round']['plans'] if plan['batch']==batch['id'])
    assert (first['released'],first['not_released'],first['exceptions'])==(45,5,3)
    assert sum(i['unexplained'] for i in report['quality'] if i['standard']=='V4 test')==3
    assert {i['code'] for i in report['detail']['rows'] if i['batch']==batch['id']}=={'000042','000043','000044'}
    assert {x[2]:x[4] for x in one+two}=={f'{i:06d}':10 if 42<=i<45 else 6 for i in range(50)}



def test_preflight_week_and_transfer_twenty_of_fifty(clients):
    from test_review_handoff import another_reviewer
    planner,reviewer,second,outsider=clients
    pkg,batch,path=create_v4_draft(planner)
    for period,expected in [('2027-01',['2026-07','2026-12']),('2026-W53',['2026-06','2026-11'])]:
        params=dict(warehouse='UK_MAIN',period=period)
        preview=ok(planner.get(P+'/plan-preview',params=params))
        assert preview['months'][::5]==expected and preview['rule']=='V4 test'
        assert outsider.get(P+'/plan-preview',params=params).status_code==403
    preview=ok(planner.get(P+'/plan-preview?warehouse=UK_MAIN&period=2026-12'))
    assert batch['number'] in preview['existing']
    assert post(planner,'/batches',dict(warehouse='UK_MAIN',period='2026-12',title='旧预览',expected_rule_id='expired')).status_code==409
    draft=ok(planner.get(P+path))
    job=bound(planner,draft,fifty(pkg),'handoff.xlsx')
    saved=ok(post(planner,job+'/commit',dict(version_id=draft['id'],revision=draft['revision'])))
    ok(post(planner,path+'/submit',{'revision':saved['revision']}))
    entry=next(b for b in ok(reviewer.get(P+'/batches')) if b['id']==batch['id'])
    assert entry['stage_seconds'] is not None and not entry['has_release']
    rev=claim(reviewer,path)['revision']
    lines=ok(reviewer.get(P+path,params={'page_size':100}))['items']
    selected=[x['id'] for x in lines[:20]]
    done=ok(post(reviewer,path+'/reviews',dict(revision=rev,ids=selected,decision='APPROVED',reason='确认')))
    uid=another_reviewer(second)
    transfer=ok(post(reviewer,path+'/transfer',dict(revision=done['revision'],reviewer_id=uid)))
    data=ok(second.get(P+path+'?filter=pending'))
    assert data['total']==data['handoff']['pending']==30 and data['handoff']['last_code']
    assert post(reviewer,path+'/reviews',dict(revision=transfer['revision'],ids=[lines[-1]['id']],decision='APPROVED')).status_code in (403,409)
    assert not (set(selected)&{r['id'] for r in data['items']})


def test_clock_and_response_categories():
    from types import SimpleNamespace
    from copy import deepcopy
    from backend.review_workflow import elapsed,responses
    assert elapsed('2026-12-11T17:00:00+00:00','2026-12-14T10:00:00+01:00')==64*3600
    assert elapsed('',None) is None and elapsed('2026-12-10','2026-12-12') is None
    old=[]
    for i in range(5):
        row,_=case(material_code=f'{i:05d}')
        old.append(dict(row,id=str(i),decision=dict(status='REJECTED',reason='修改',adjusted_plan='0')))
    new=deepcopy(old)
    for row in new:
        row.update(decision=None,return_requested=True)
    for i,(key,value) in enumerate([('sea_plan_qty',6),('air_plan_qty',3),('on_hand_qty',99),('reason','已核实')]):
        new[i]['input'][key]=value
    delta=list(responses(SimpleNamespace(items=old,state='RETURNED'),SimpleNamespace(items=new)))
    assert [d['kind'] for d in delta]==['quantity','quantity','basis','note','unanswered']
    assert all(d['trial']=='0' for d in delta)


def test_purpose_filter_overlaps_are_unique():
    from backend.table_query import query_items
    rows=[]
    for i in range(4):
        row,_=case(material_code=str(i),air_plan_qty=4 if i==1 else 0,sea_plan_qty=10 if i<2 else 6)
        rows.append(dict(row,id=str(i),decision=None))
    rows[0]['decision']=dict(status='APPROVED')
    rows[2]['input']['trial_sea_qty']='0'
    assert [r['id'] for r in query_items(rows,filter='any:air,ABOVE,trial/pending',reviewing=True)]==['1','2']


def test_duplicate_source_keeps_lookup_digest():
    from backend.v4_sources import pack, read_columns
    from openpyxl import Workbook
    wb=Workbook()
    for name,values in [('价格',[99,201]),('体积',[250001,200])]:
        tab=wb.create_sheet(name)
        tab.append(['物料编码',name])
        for value in values:tab.append(['A1',value])
    checks={}
    table=read_columns(wb,diagnostics=checks)
    assert table=={'a1':['201','250001']}
    assert checks=={'a1':{'volume_conflict','price_conflict'}}
    assert pack(read_columns(wb))==pack(table)
    wb.close()


def test_quantity_file_preview_distinguishes_zero_blank_and_absent(clients):
    p=clients[0]
    pkg,batch,path=create_v4_draft(p)
    draft=ok(p.get(P+path))
    file=bound(p,draft,fifty(pkg),'first.xlsx')
    ok(post(p,file+'/commit',dict(version_id=draft['id'],revision=draft['revision'])))
    draft=ok(p.get(P+path))
    row=next(x for x in draft['items'] if x['input']['material_code']=='000000')
    ok(p.patch(P+path+'/items',json=dict(revision=draft['revision'],changes=[
        dict(id=row['id'],values={'air_plan_qty':'4'})])))
    draft=ok(p.get(P+path))
    def check(columns,value,mode='update_quantities'):
        file=bound(p,draft,(f'物料号,海运计划{columns}\n000000,7{value}\n').encode('utf-8-sig'),'check.csv')
        spec=dict(version_id=draft['id'],revision=draft['revision'],mode=mode)
        return file,spec,ok(post(p,file+'/impact',spec))
    _,_,removed=check('', '', 'replace')
    assert len(removed['removed'])==49 and removed['after']['rows']==1
    _,_,missing=check('','')
    assert 'air_plan_qty' in missing['absent'] and missing['after']['air']=={'pcs':'4'}
    j,old,blank=check(',空运计划',',')
    assert blank['blank']['air_plan_qty']==1 and blank['after']['air']=={'pcs':'4'}
    k,spec,zero=check(',空运计划',',0')
    assert zero['zeros']['air_plan_qty']==1 and zero['after']['air']=={'pcs':'0'}
    unchanged=ok(p.get(P+path))
    assert unchanged['revision']==draft['revision'] and unchanged['total']==50
    ok(post(p,k+'/commit',spec))
    assert post(p,j+'/commit',old).status_code==409
    assert ok(p.get(P+path+'/confirmation'))['quantities']['air']=={'pcs':'0'}


def test_quantity_receipt_names_cells_and_disallows_partial_commit(clients):
    from openpyxl import Workbook
    p=clients[0]
    _,batch,path=create_v4_draft(p)
    draft=ok(p.get(P+path))
    wb=Workbook()
    sheet=wb.active
    sheet.append(['物料号','海运计划','空运计划','调整后计划'])
    sheet.append(['X',4,0,None])
    sheet.append(['Y','10%',0,None])
    sheet.append(['Z',1,-1,'非法'])
    sheet.append(['M','=2+2',0,None])
    sheet.append(['N',0.15,0,None])
    sheet['B6'].number_format='0%'
    file=BytesIO()
    wb.save(file)
    wb.close()
    j=bound(p,draft,file.getvalue(),'invalid.xlsx')
    problems=ok(p.get(P+'/jobs/'+j.split('/')[-1]))['issues']
    cells={i['cell']:i['raw_value'] for i in problems if i['severity']=='block'}
    assert cells=={'B3':'10%','C4':'-1','D4':'非法','B5':'=2+2','B6':'0.15'}
    assert "'=2+2" in p.get(P+j+'/errors').content.decode('utf-8-sig')
    for action in ('impact','commit'):
        assert post(p,j+'/'+action,dict(version_id=draft['id'],revision=draft['revision'])).status_code==422
    assert not ok(p.get(P+path))['items']


def test_trial_gap_and_mixed_units():
    from backend.quantity_review import quantity_change,trial_summary
    row,_=case(sea_plan_qty=8,on_hand_qty=112,replacement_target=100,sales_target=100)
    assert row['result']['future_qty']=='120' and row['result']['residual_excess']=='12'
    assert trial_summary(row,0,50000)=={'future':'112','gap':'12','volume_delta':'-0.4'}
    assert trial_summary(row,None,50000) is None
    assert trial_summary(row,0,None)['volume_delta'] is None
    first=dict(row['input'],uom='SET')
    second=dict(row['input'],uom='PCS',sea_plan_qty=4)
    assert quantity_change([first],[second])['delta']['sea']=={'SET':'-8','pcs':'4'}


def test_offline_choices_fail_closed():
    from scripts.evaluate_explanations import proposal,render,samples
    rows=list(samples())
    assert len(rows)==36
    for row in rows:
        valid=proposal(row)
        fallback=render(row)
        assert render(row,valid)['origin']=='validated-choice'
        for change in (dict(unit='XXX'),dict(version='old'),dict(source='other'),dict(amount=99999),
                       dict(command='release'),dict(reason='submit'),dict(reference='unverified')):
            assert render(row,{**valid,**change})==fallback
        assert render(row,[])==render(row,None)==fallback


def test_template_volume_and_explicit_legacy_rollback(clients, monkeypatch):
    from datetime import date
    from types import SimpleNamespace
    from backend.db import PartVolume,SessionLocal
    from backend.quantity_review import stage_quantities,line_context
    row,rule=case(material_code='QA-PACK',v4_lookup=['201','250001'])
    assert row['result']['large_value_flag']=='大金额、大体积'
    version=SimpleNamespace(submitted_at='2026-12-09T23:50:00+00:00')
    with SessionLocal.begin() as db:
        db.add(PartVolume(material_key='qa-pack',unit_cm3='80000',source='test',effective_on=date(2026,12,10)))
        db.flush()
        assert stage_quantities(db,version,[row])['volume']=='2.50001'
        assert line_context(db,version,row,rule)['pack_cm3']=='250001'
        monkeypatch.setenv('PLAN_REVIEW_VOLUME_SOURCE', 'legacy')
        assert stage_quantities(db,version,[row])['volume'] is None
        db.add(PartVolume(material_key='qa-pack',unit_cm3='20000',source='test',effective_on=date(2026,12,9)))
        db.flush()
        assert stage_quantities(db,version,[row])['volume']=='0.2'
        assert line_context(db,version,row,rule)['pack_day']=='2026-12-09'
        other,_=case(material_code='QA-PACK')
        assert not other['result']['large_value_flag'] and stage_quantities(db,version,[other])['volume']=='0.2'


def test_closed_denominator_and_missing_warehouse(clients):
    from types import SimpleNamespace as Record
    from backend.work_records import first_round_summary
    from backend.db import SessionLocal,Warehouse
    from backend.rule_coverage import coverage
    rd=Record(batch='A',title='A',number='A')
    states=['APPROVED']*42+['EXCEPTION_APPROVED']*3+['NOT_RELEASED']*5+['AWAITING']*2+['UNKNOWN']
    rows=[Record(at='2026-12-11',rd=rd,line=Record(first_submission=True,submission_outcome=s)) for s in states]
    counts=first_round_summary(rows)['total']
    assert counts==dict(released=45,not_released=5,pending=2,unknown=1,exceptions=3)
    _,rule=case()
    with SessionLocal.begin() as db:
        db.add(Warehouse(code='QA_EMPTY',name='Empty',market='DE'))
        rule.scope='WAREHOUSE'
        rule.scope_code='QA_EMPTY'
        report=coverage(db,Record(warehouses=['QA_EMPTY']),rule)
        assert report[0]['state']=='missing' and report[0]['changed'] is None
        assert coverage(db,Record(warehouses=['UK_MAIN']),rule)==[]
