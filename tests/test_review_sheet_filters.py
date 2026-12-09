from datetime import datetime
from hashlib import sha256
from types import SimpleNamespace
from openpyxl import Workbook

from backend.db import Job, SessionLocal, Version
from backend.export_layout import standard_layout
from backend.review_columns import review_columns
from backend.rules import calculate, default_package, upgrade_to_v3_1130
from backend.table_query import COLUMNS
from test_api import P, clients, current, post
from test_rules import row


def test_source_header_order_and_date_format(tmp_path,monkeypatch):
    filename='a'*32+'.xlsx'
    workbook=Workbook()
    sheet=workbook.active
    sheet.title='审核表'
    headers=[c.header for c in standard_layout('v3_1130').columns]
    headers[4],headers[5]=headers[5],headers[4]
    dates=[datetime(2026,m,1) for m in range(5,11)]
    headers[13:19]=dates
    sheet.append(headers)
    sheet.append(['QA-001'])
    for index in range(14,20):
        sheet.cell(1,index).number_format='yyyy"年"m"月"'
    workbook.save(tmp_path/filename)
    workbook.close()
    reference={'format':'v3_1130','sheet':'审核表','file_id':filename,'sha256':sha256((tmp_path/filename).read_bytes()).hexdigest()}
    monkeypatch.setattr('backend.review_columns.export_layout_reference',lambda *args:reference)
    batch=SimpleNamespace(warehouse='UK_MAIN',period='2026-11')
    version=SimpleNamespace(items=[{'input':{'month_labels':list(map(str,dates))}}])
    rule=SimpleNamespace(package=upgrade_to_v3_1130(default_package()))
    columns=review_columns(None,batch,version,rule,None,tmp_path,COLUMNS)
    assert [c['label'] for c in columns[4:6]]==['物料分类ABC','本地ABC']
    assert [c['label'] for c in columns[13:19]]==[f'2026年{m}月' for m in range(5,11)]


def test_workbook_columns_use_version_and_calendar(tmp_path):
    def columns(package, dates):
        version = SimpleNamespace(items=[{'input':{'month_labels':labels}} for labels in dates])
        batch = SimpleNamespace(warehouse='UK_MAIN',period='2027-01')
        return review_columns(None,batch,version,SimpleNamespace(package=package),None,tmp_path,COLUMNS)

    package = upgrade_to_v3_1130(default_package())
    labels = [str(datetime(2026,m,1)) for m in range(5,11)]
    cols = columns(package,[labels])
    sheet = [c for c in cols if c['sheet']]
    assert [c['key'] for c in sheet] == [c.field for c in standard_layout('v3_1130').columns]
    assert len(sheet) == 43
    assert [c['label'] for c in sheet[4:7]] == ['本地ABC','物料分类ABC','是否是重点车型']
    assert [c['label'] for c in sheet[13:19]] == [f'26/{m:02}' for m in range(5,11)]
    assert [c['label'] for c in sheet[-5:]] == ['审批建议','审批是否同意','调整后计划','调整后是否同意','备注']
    assert 'override' in [c['key'] for c in cols[43:] if not c['sheet']]
    assert [c['label'] for c in columns(package,[])[13:19]] == [f'2026-{m:02} 销量' for m in range(7,13)]
    mixed=columns(package,[labels,[str(datetime(2025,m,1)) for m in range(5,11)]])
    assert all('第' in c['label'] for c in mixed[13:19])
    older=[c['key'] for c in columns(default_package(),[]) if c['sheet']]
    assert 'net_supply_before_plan' in older and 'open_order_net_qty' not in older


def test_checklist_counts_across_pages_and_actions(clients):
    planner,_,_,spain = clients
    _,version=current(planner)
    path='/versions/'+version['id']
    rows=[]
    for idx,(model,local,sea) in enumerate([
        ('Seal','B','0'),('SEAL','B',0),('seal','C','2'),('Dolphin','B','10.0'),('','B',None),
    ]):
        inp=row(material_code=f'{idx:03}',vehicle_model=model,local_abc=local,material_abc='A',sea_plan_qty=sea,
                monthly_sales={'May':'0','June':2},month_labels=['May','June'])
        rows.append({'id':str(idx),'input':inp,'result':calculate(inp),'decision':None})
    with SessionLocal.begin() as db:
        db.get(Version,version['id']).items=rows

    def request(endpoint,filters):
        response=post(planner,path+endpoint,filters)
        assert response.status_code==200,response.text
        return response.json()

    selected={'vehicle_model':{'values':[' sEaL ']},'local_abc':{'values':['b']}}
    page=request('/table?page_size=1&page=2',selected)
    assert page['total']==2 and [r['id'] for r in page['items']]==['1']
    assert page['items'][0]['table_values']['month0']=='0'
    assert page['items'][0]['table_values']['local_abc']=='B'
    assert page['items'][0]['table_values']['material_abc']=='A'
    options=request('/column-options/vehicle_model',selected)['options']
    assert [(o['label'],o['count']) for o in options]==[('Dolphin',1),('Seal',2),('',1)]
    options=request('/column-options/vehicle_model',{})['options']
    assert [(o['label'],o['count']) for o in options]==[('Dolphin',1),('Seal',3),('',1)]
    numbers=request('/column-options/sea_plan_qty',{})['options']
    assert [o['value'] for o in numbers]==['0','2','10','']
    assert [o['count'] for o in numbers]==[2,1,1,1]
    assert request('/selection',{'sea_plan_qty':{'values':['0.00']}})['ids']==['0','1']
    assert request('/selection',{'sea_plan_qty':{'blank':'only'}})['ids']==['4']
    assert request('/selection',{'vehicle_model':{'op':'eq','term':'seAL'}})['ids']==['0','1','2']
    assert request('/selection',{'vehicle_model':{'join':'or','conditions':[{'op':'starts','term':'dOL'},{'blank':'only'}]}})['ids']==['3','4']
    assert request('/selection',{'sea_plan_qty':{'join':'and','conditions':[{'op':'ge','term':'2'},{'op':'lt','term':'10'}]}})['ids']==['2']
    assert request('/selection',{'material_code':{'values':['0']}})['ids']==[]
    codes=[f'{n:03}' for n in range(500)]
    assert request('/selection',{'material_code':{'values':codes}})['ids']==['0','1','2','3','4']
    ids=request('/selection',selected)['ids']
    job=post(planner,'/exports',{'version_id':version['id'],'scope':'filtered','column_filters':selected})
    assert job.status_code==200,job.text
    with SessionLocal() as db:
        assert [r['id'] for r in db.get(Job,job.json()['id']).payload['items']]==ids==['0','1']
    assert post(spain,path+'/column-options/vehicle_model',{}).status_code==403
    assert post(spain,path+'/table',{}).status_code==403
