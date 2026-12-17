from io import BytesIO

from openpyxl import Workbook, load_workbook

from backend.adapters import parse_file
from backend.exporting import export_workbook
from backend.rules import calculate, default_package, upgrade_to_v3_1130
from backend.template_assets import dated_v3_template


def new_package():
    return upgrade_to_v3_1130(default_package('V3'))


def input_book(package):
    # This fixture deliberately exercises the historical AA/AB column layout.
    if package.get('model') == 'V4':
        from backend.v4 import ZERO_REVISION
        package = {**package, 'v4_revision':ZERO_REVISION}
    template = load_workbook(BytesIO(dated_v3_template('2026-12',package=package)), read_only=True)
    book = Workbook()
    ws = book.active
    ws.title = '审核表'
    ws.append(list(next(template.worksheets[0].values)))
    template.close()
    for cell, value in {'A2':'EX-01','B2':'示例部件','F2':'A','H2':12000,'I2':5000,
                        'T2':0,'U2':1,'V2':67,'W2':-2,'AA2':5,'X2':0.01,'Y2':8,'Z2':9,
                        'AC2':'=V2+W2+AA2+AB2'}.items():
        ws[cell]=value
    for col in range(14,20): ws.cell(2,col,1)
    out=BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()


def test_1130_parses_review_and_standard_entries_and_exports_editable_visible_formula():
    pkg=new_package()
    body=input_book(pkg)
    for kind in ('plan','v3','standard'):
        read=parse_file(body,'test.xlsx',kind)
        assert read['kind']=='v3' and read['basis_code']=='V3_1130_OPEN' and read['issues']==[]
        item,=read['items']
        assert item['source_schema']=='V3-1130' and item['source']['adapter']=='PLAN-V3-1130'
        assert item['open_order_net_qty']=='-2' and 'net_supply_before_plan' not in item
        assert item['source_formulas']['future_qty']['formula']=='=V2+W2+AA2+AB2'
        assert (item['replacement_target'],item['sales_target'],item['sea_plan_qty'],item['air_plan_qty'])==('8','9','5','0')
    result=calculate(item,pkg)
    assert result['future_qty']=='70'
    blob=export_workbook({'items':[{'input':item,'result':result}], 'rule_package':pkg})
    for cached, value in ((False,'=V2+W2+AA2+AB2'),(True,70)):
        export=load_workbook(BytesIO(blob),data_only=cached,read_only=True)
        sheet=export.active
        assert sheet['W1'].value=='未清（在途+在订-缺货）' and sheet['W2'].value==-2
        assert sheet['AC2'].value==value
        export.close()


def test_1130_download_uses_scoped_keywords_and_thresholds_and_updated_english_comments():
    pkg=new_package()
    pkg['params']['dangerous_fixed']=7
    pkg['keywords']['maintenance']=['合成滤芯']
    pkg['overrides']={'EX-TEST':'normal'}
    book=load_workbook(BytesIO(dated_v3_template('2026-12','en',pkg)))
    try:
        sheet=book['审核表']
        assert all(cell.comment and cell.comment.text for cell in sheet[1])
        assert sheet['AA1'].value.startswith('Sea freight') and sheet['AB1'].value.startswith('Air freight')
        assert sheet['AA1'].fill.fgColor==sheet['AB1'].fill.fgColor!=sheet['X1'].fill.fgColor
        assert 'AA' in sheet['AA1'].comment.text and 'outstanding' in sheet['W1'].comment.text
        assert sheet['N1'].value.startswith('2026-06 sales') and 'AA2001+AB2001' in sheet['AC2001'].value
        rules=book['Review Logic']
        assert rules['H11'].value==7 and rules['I3'].value=='合成滤芯' and rules['I4'].value is None
        assert (rules['L3'].value,rules['M3'].value,rules['O2'].value)==('EX-TEST','normal',1)
    finally:
        book.close()
