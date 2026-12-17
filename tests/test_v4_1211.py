from io import BytesIO
from types import SimpleNamespace

from openpyxl import Workbook, load_workbook

from backend import releases, v4
from backend.adapters import parse_file
from backend.exporting import export_workbook, execution_basis
from backend.rules import calculate, default_package, validate_package
from backend.services import trial_quantity
from backend.table_query import display_row
from backend.template_assets import dated_v3_template
from test_v3_1130_rules import plan
from test_api import clients, claim, post, P
from test_data import upload


def case(**changes):
    item=plan(**{'on_hand_qty':0,'open_order_net_qty':0,'sea_plan_qty':10,'air_plan_qty':0,
                 'avg_sales_3m':1,'avg_sales_6m':1,'replacement_target':5,'sales_target':8,
                 'material_name':'普通部件','fleet_qty':15000,'source_schema':'V4-1211',**changes})
    rule=SimpleNamespace(package=default_package('V4'))
    rule.package['params']['target_ratio_threshold']=2
    return {'input':item,'result':calculate(item,rule.package)},rule


def test_adjustment_is_optional_and_only_substitutes_sea_quantity(monkeypatch):
    row,rule=case()
    assert validate_package(rule.package)==[]
    assert row['result']['advice']=='备货多，建议减少2pcs；周转过高预警'
    assert trial_quantity(row,rule,'')==(None,None)
    assert trial_quantity(row,rule,6)==('6','备货合理')
    assert trial_quantity(row,rule,0)==('0','备货少，建议增加5pcs；周转过低预警')
    air,_=case(air_plan_qty=2)
    assert trial_quantity(air,rule,8)==('8','备货多，建议减少2pcs；周转过高预警')
    row['decision']={'status':'APPROVED','adjusted_plan':'6','adjusted_advice':'备货合理','reviewer_name':'复审员'}
    assert row['input']['sea_plan_qty']==10 and row['result']['future_qty']=='10'
    assert display_row(row)['adjusted_decision']=='备货合理'
    version=SimpleNamespace(seq=1,finalized_at='2026-12-11')
    batch=SimpleNamespace(number='TEST')
    monkeypatch.setattr(releases,'release_rows',lambda *args:iter([(version,row)]))
    data,_=releases.packing_workbook(None,batch,'zh')
    book=load_workbook(BytesIO(data),read_only=True,data_only=True)
    assert next(book.active.values)[4]=='核准海运量'
    assert book.active['E2'].value==10
    book.close()
    exported=export_workbook({'items':[row],'metadata':{'版本状态':'APPROVED'},'rule_package':rule.package,
                              'execution':execution_basis('APPROVED',[row],True)})
    for cached in (True,False):
        book=load_workbook(BytesIO(exported),read_only=True,data_only=cached);s=book.active
        assert [s[key].value for key in ('AO1','AP1','AQ1','AR1','AS1','AT1')]==['审批建议','首次审批是否同意','海运调整后数量','空运调整后数量','调整后是否同意','计划备注']
        assert s['AQ2'].value==6
        ap=s['AS2'].value
        assert s['AR2'].value is None
        if cached: assert ap=='备货合理'
        else: assert '$AQ' in ap or 'AQ2' in ap
        book.close()


def test_reference_matching_abc_floors_and_old_rules():
    row,rule=case(material_abc='X',local_abc='B',avg_sales_3m=0,avg_sales_6m=0,replacement_target=0,fleet_qty=100)
    assert row['result']['audit_abc']=='B' and row['result']['lower']=='12'
    assert v4.abc({'material_abc':'d','local_abc':'A'})=='D'
    assert v4.abc({'material_abc':'','local_abc':'N1'})=='N1'
    for price,volume,expected in [(200,250000,'中金额'),(100,250001,'中金额、大体积'),(201,250000,'大金额'),(99,250001,'大体积')]:
        assert v4.label(price,volume,rule.package['params'])==expected
    small,_=case(material_name='侧围总成螺栓')
    assert (small['result']['lower'],small['result']['upper'],small['result']['review_mode'])==('0','10000','EXEMPT')
    none,_=case(material_name='大梁式车架')
    assert none['result']['lower']==none['result']['upper']=='0'
    inverted,_=case(replacement_target=0,sales_target=0)
    assert (inverted['result']['lower'],inverted['result']['upper'],inverted['result']['quantity_status'])==('0','0','ABOVE')
    original = calculate(inverted['input'], {**rule.package, 'v4_revision':v4.FIRST_REVISION})
    assert (original['lower'],original['upper'],original['quantity_status'])==('1','0','ABOVE')
    assert original['v4_revision']==v4.FIRST_REVISION
    assert 'v4_revision' not in calculate(row['input'],default_package('V3'))
    assert v4.turnover_warning(84,'9.33333333333333',rule.package['params']) is None
    assert v4.turnover_warning(3,'0.333333333333333',rule.package['params'])=='周转过高'


def test_v4_template_and_unsigned_import():
    rule=default_package('V4')
    for lang in ('zh','en'):
        book=load_workbook(BytesIO(dated_v3_template('2026-12',lang,rule)),read_only=True)
        headers=next(book.active.values)
        assert [headers[i].splitlines()[-1] for i in range(40,46)]==['审批建议','首次审批是否同意','海运调整后数量','空运调整后数量','调整后是否同意','计划备注']
        assert all(book.active[ref].data_type=='f' for ref in ('K2','AJ2','AK2','AS2','AS2001'))
        assert all(book.active[ref].data_type!='f' for ref in ('AQ2', 'AR2', 'AT2'))
        assert 'IF($AQ2="",$AB2,$AQ2)+IF($AR2="",$AC2,$AR2)' in book.active['AS2'].value
        book.close()
    wb=Workbook();ws=wb.active;ws.title='审核表'
    ws.append(headers)
    for ref,value in {'A2':'SKU-1','B2':'部件','H2':1200,'U2':0,'V2':0,'W2':2,'X2':1,'AB2':10,'AQ2':0,
                      'AP2':'同意','AS2':'同意','K2':'假的标识','AT2':'下一轮测试'}.items():
        ws[ref]=value
    for name,values in [('价格',[99,201]),('体积',[250001,0])]:
        tab=wb.create_sheet(name);tab.append(['物料编码',name])
        for value in values:tab.append(['sku-1',value])
    output=BytesIO();wb.save(output);wb.close()
    result=parse_file(output.getvalue(),'test.xlsx','plan');item,=result['items']
    assert result['issues']==[] and item['source_schema']=='V4-1217' and result['basis_code']=='V4_1217_OPEN'
    assert item['v4_lookup']==['201','250001'] and item['trial_sea_qty']=='0' and item['reason']=='下一轮测试'
    assert 'decision' not in item and 'large_value_flag' not in item
    assert calculate(item,rule)['large_value_flag']=='大金额、大体积'


def create_v4_draft(planner):
    from backend.db import Rule, SessionLocal, uid
    from backend.services import active_rule
    from test_planner_reference import ok
    pkg=default_package('V4')
    with SessionLocal.begin() as db:
        old=active_rule(db,'UK_MAIN')
        old.active=False
        db.flush()
        db.add(Rule(id=uid(),name='V4 test',scope=old.scope,scope_code=old.scope_code,state='PUBLISHED',
                    creator=old.creator,active=True,package=pkg))
    batch=ok(post(planner,'/batches',{'warehouse':'UK_MAIN','period':'2026-12','title':'V4 test'}))
    return pkg, batch, '/versions/'+batch['current_id']


def test_submitted_plan_review_preview_and_release_use_separate_quantities(clients):
    from test_1130_workbooks import input_book
    from test_planner_reference import ok
    planner,reviewer,_,_=clients
    pkg,batch,path=create_v4_draft(planner)
    draft=ok(planner.get(P+path))
    assert draft['rule']['model']=='V4'
    source=load_workbook(BytesIO(input_book(pkg)))
    sheet=source.active
    for ref,value in {'AA2':10,'V2':0,'W2':0,'Y2':6,'Z2':8,'AN2':'同意','AR2':'test'}.items():
        sheet[ref]=value
    out=BytesIO();source.save(out);source.close()
    job=upload(planner,'plan',out.getvalue(),'v4.xlsx')
    ok(post(planner,'/imports/'+job['id']+'/commit',{'version_id':draft['id'],'revision':draft['revision']}))
    draft=ok(planner.get(P+path));row,=draft['items']
    assert row['decision'] is None
    ok(post(planner,path+'/submit',{'revision':draft['revision']}))
    signed=claim(reviewer,path)
    step=path+'/items/'+row['id']+'/adjusted-advice'
    assert ok(post(reviewer,step,{'adjusted_plan':6}))['advice']=='备货合理'
    assert ok(reviewer.get(P+path))['revision']==signed['revision']
    rejected=ok(post(reviewer,path+'/reviews',{'revision':signed['revision'],'ids':[row['id']],'decision':'REJECTED','adjusted_plan':6}))
    saved=ok(reviewer.get(P+path+'/items/'+row['id']))
    assert saved['decision']['status']=='REJECTED' and saved['decision']['adjusted_plan']=='6'
    assert saved['table_values']['adjusted_plan'] is None and saved['table_values']['order_total']=='10'
    approved=ok(post(reviewer,path+'/reviews',{'revision':rejected['revision'],'ids':[row['id']],'decision':'APPROVED'}))
    ok(post(reviewer,path+'/finalize',{'revision':approved['revision']}))
    sheet=reviewer.get(P+'/batches/'+batch['id']+'/released.xlsx')
    assert sheet.status_code==200
    wb=load_workbook(BytesIO(sheet.content),read_only=True,data_only=True)
    assert wb.active['E2'].value==10
    wb.close()


def test_v4_reimport_after_rejection_recalculates_ap_without_importing_a_decision(clients):
    from test_1130_workbooks import input_book
    from test_export_layout import export_bytes, workbook_bytes
    from test_planner_reference import ok
    planner, reviewer, *_ = clients
    pkg, _, path = create_v4_draft(planner)

    def commit(blob, **selection):
        draft=ok(planner.get(P+path))
        job=upload(planner,'plan',blob,'trial.xlsx')
        return ok(post(planner,'/imports/'+job['id']+'/commit',{'version_id':draft['id'],'revision':draft['revision'],**selection}))

    book=load_workbook(BytesIO(input_book(pkg)))
    for ref,value in {'V2':0,'W2':0,'AA2':10,'AB2':0,'Y2':6,'Z2':8}.items():
        book.active[ref]=value
    first=commit(workbook_bytes(book))
    ok(post(planner,path+'/submit',{'revision':first['revision']}))
    checked=claim(reviewer,path)
    row_id=checked['items'][0]['id']
    rejected=ok(post(reviewer,path+'/reviews',{'revision':checked['revision'],'ids':[row_id],
                                                'decision':'REJECTED','adjusted_plan':6}))
    returned=ok(post(reviewer,path+'/return',{'revision':rejected['revision']}))
    path='/versions/'+returned['version_id']
    book=load_workbook(BytesIO(export_bytes(planner,returned['version_id'])))
    assert book.active['AQ2'].value is None
    book.active['AQ2']=0
    book.active['AS2']=book.active['AP2']='同意'
    edited=workbook_bytes(book)
    for selection in ({}, {'adjusted_sea_rows':[2]}):
        commit(edited, **selection)
        record=ok(planner.get(P+path+'/items/'+row_id))
        assert record['input']['sea_plan_qty']=='0' and record['table_values']['adjusted_plan']=='0'
        assert record['decision'] is None and record['previous_decision']['adjusted_plan']=='6'
        content=export_bytes(planner,returned['version_id'])
        formulas=load_workbook(BytesIO(content),read_only=True)
        assert formulas.active['AS1'].value=='调整后是否同意' and formulas.active['AS2'].data_type=='f'
        formulas.close()
        cached=load_workbook(BytesIO(content),data_only=True,read_only=True)
        assert cached.active['AB2'].value==10 and cached.active['AQ2'].value==0
        assert cached.active['AS2'].value==record['table_values']['adjusted_decision']
        assert '建议增加' in cached.active['AS2'].value
        cached.close()
