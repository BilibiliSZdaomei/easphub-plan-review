"""Private V4 sheets stay complete and local to the authorized plan."""
from datetime import date
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.styles import PatternFill

from backend import reference_archive as archive, v4_sources as vs
from backend.db import SessionLocal
from backend.part_volumes import import_volumes
from test_api import clients, P, post
from test_export_layout import export_bytes, workbook_bytes
from test_planner_reference import ok
from test_template_1217 import TABS, layout
from test_quantity_rounds import amounts, review, submit, table
from test_v4_1217 import create_v4_draft, example_book, import_file


def workbook():
    book = load_workbook(BytesIO(example_book()))
    del book['体积']
    prices = book.create_sheet('价格')
    volume = book.create_sheet('体积')
    prices['A1'], prices['B1'], prices['M1'], prices['N1'] = '物料编码', 'SAP物料名称', '价格', 'FOB欧元价格'
    volume['A1'], volume['AM1'], volume['AZ1'], volume['BI1'] = '物料编码', '体积', '不可运输方式', '适用范围'
    prices.column_dimensions['B'].width = 38
    prices['M1'].fill = PatternFill('solid', fgColor='FFAADDFF')
    for n, code in enumerate(['TEST-2', 'TEST-2', '000009', 'TEST-3'], 2):
        prices['A'+str(n)], volume['A'+str(n)] = code, code
        prices['N'+str(n)] = f'=M{n}*0.894'
    prices['M2'], prices['M3'], prices['M4'], prices['M5'] = 1, 5, 75, 0
    volume['AM2'], volume['AM3'], volume['AM4'] = 10000, 30000, 210
    volume['BI4'], volume['AZ4'] = '原始范围', 'SEA, AIR'
    book.create_sheet('内部临时表')['A1'] = '不应外带'
    return workbook_bytes(book)


def install_reference():
    from backend.template_1217 import LAYOUT_ID
    blob = workbook()
    _, data, count = vs.read_reference(blob)
    parsed = vs.SOURCE_1217, data, count
    with SessionLocal.begin() as db:
        vs.store(db, parsed)
        vs.store(db, (LAYOUT_ID, layout(), 0))
        archive.install(db, parsed, blob)
        archive.install(db, parsed, blob)
        import_volumes(db, {'test-2': ('TEST-2', Decimal(900000), 'volume')}, date(2020, 1, 1))
    return blob


def check_sheets(blob, expected):
    with ZipFile(BytesIO(blob)) as out, ZipFile(BytesIO(expected)) as original:
        for name, sheet in archive.sheet_paths(original).items():
            assert original.read(sheet) == out.read(archive.sheet_paths(out)[name])
    saved = load_workbook(BytesIO(blob))
    assert '内部临时表' not in saved.sheetnames
    assert (saved['价格'].max_column, saved['体积'].max_column) == (14, 61)
    assert saved['价格']['M1'].fill.fgColor.rgb == 'FFAADDFF'
    assert saved['价格'].column_dimensions['B'].width == 38
    assert saved['价格']['N3'].value == '=M3*0.894'
    assert saved['价格']['A4'].value == '000009'
    assert saved['体积']['AZ4'].value == 'SEA, AIR'
    return saved


def test_catalog_is_complete_even_for_an_empty_filter_and_unrelated_plan(clients):
    planner = clients[0]
    _, batch, path = create_v4_draft(planner)
    original = install_reference()
    vid = batch['current_id']

    def download(**opts):
        result = planner.get(P + '/template', params=dict(kind='v4', **opts))
        assert result.status_code == 200
        return result.content

    blank = check_sheets(download(version_id=vid, lang='en'), original)
    assert blank.active['A2'].value is None
    assert blank.sheetnames == TABS
    assert '$M$80000' in blank.active['K2'].value
    assert '$AM$80000' in blank.active['K2'].value
    assert '$AZ$80000' in blank.active['AD2'].value
    blank.close()
    import_file(planner, path, example_book())
    info = ok(planner.get(P + path + '/overview?missing_page=1'))
    assert info['volume_source'] == 'template' and not info['can_fill']
    assert info['price_matched'] == 2 and info['matched'] == 1
    assert [info[k] for k in ('sea_eur','air_eur','total_eur')] == ['44.7', '8.94', '53.64']
    assert Decimal(info['total_m3']) == Decimal('0.12') and Decimal(info['total_usd']) == 60
    assert len(info['missing_prices']) == 3 and info['partial_price'] and info['partial_volume']
    for search, lines in [('test-2', 1), ('no match', 0)]:
        out = export_bytes(planner, vid, scope='filtered', q=search)
        saved = check_sheets(out, original)
        assert saved.active.max_row == lines + 1
        if lines:
            assert '$M$80000' in saved['计算依据']['AI2'].value
            assert '$AM$80000' in saved['计算依据']['AJ2'].value
            assert '$AZ$80000' in saved.active['AD2'].value
        saved.close()

    edit = check_sheets(export_bytes(planner, vid), original)
    edit.create_sheet('保养件清单')['A2'] = '临时上传内容'
    edit['价格']['M3'], edit['体积']['AM2'] = 7, 25000
    edit['价格']['M4'], edit['体积']['BI4'] = 108, '未参审物料也可维护'
    edit['价格']['M5'] = None
    changed = workbook_bytes(edit)
    import_file(planner, path, changed)
    data = ok(planner.get(P + path + '/overview'))
    assert data['price_matched'] == 1
    assert Decimal(data['total_usd']) == 84 and Decimal(data['total_m3']) == Decimal('0.30')
    for blob in (download(version_id=vid), export_bytes(planner, vid, scope='filtered', q='test-2')):
        book = check_sheets(blob, changed)
        if book.sheetnames[1] == '说明':
            assert book.sheetnames == TABS and book['保养件清单']['A2'].value == '示例-0'
        assert book['价格']['M4'].value == 108 and book['体积']['BI4'].value == '未参审物料也可维护'
        book.close()
    check_sheets(download(warehouse='UK_MAIN'), original).close()
    _, other, _ = create_v4_draft(planner)
    check_sheets(download(version_id=other['current_id']), original).close()


def test_returned_quantities_keep_the_two_complete_sheets(clients):
    planner, reviewer = clients[:2]
    _, batch, path = create_v4_draft(planner)
    original = install_reference()
    import_file(planner, path, original)
    submit(planner, reviewer, path)
    rows = table(reviewer, path)
    done = review(reviewer, path, [item['id'] for item in rows.values()], 'REJECTED')
    vid = ok(post(reviewer, path + '/return', dict(revision=done['revision'])))['version_id']
    draft = '/versions/' + vid
    edit = check_sheets(export_bytes(planner, vid), original)
    edit.active['AQ2'], edit.active['AR2'] = 4, 0
    edit['价格']['M3'], edit['体积']['AM2'] = 8, 20000
    changed = workbook_bytes(edit)
    import_file(planner, draft, changed)
    assert amounts(table(planner, draft)['TEST-2']) == ['10', '2', '4', '0', '4']
    info = ok(planner.get(P + draft + '/overview'))
    assert Decimal(info['total_usd']) == 32 and Decimal(info['total_m3']) == Decimal('0.08')
    assert info['total_eur'] == '28.608' and info['air_eur'] == '0'
    submit(planner, reviewer, draft)
    check_sheets(export_bytes(reviewer, vid), changed).close()
    check_sheets(export_bytes(reviewer, batch['current_id']), original).close()


def test_saved_euro_price_and_unplanned_part_are_retained(clients):
    planner = clients[0]
    _, batch, path = create_v4_draft(planner)
    original = install_reference()
    edit = load_workbook(BytesIO(original))
    edit['价格']['N3'] = 4.25
    edit['价格']['M4'] = 80
    edit['价格']['N4'] = 72.5
    edit['体积']['AM4'] = 5000
    import_file(planner, path, workbook_bytes(edit))
    info = ok(planner.get(P + path + '/overview'))
    assert [info[key] for key in ('sea_usd', 'air_usd', 'total_usd')] == ['50', '10', '60']
    assert [info[key] for key in ('sea_eur', 'air_eur', 'total_eur')] == ['42.5', '8.5', '51']
    state = ok(planner.get(P + path))
    rid = next(r['id'] for r in state['items'] if r['input']['material_code'] == 'TEST-2')
    context = ok(planner.get(P + path + '/items/' + rid + '?with_context=true'))['quantity_context']
    assert context['fob_usd'] == '5' and context['fob_eur'] == '4.25'
    ok(post(planner, path+'/items', {'revision': state['revision'], 'items': [
        {'material_code': '000009', 'sea_plan_qty': '1', 'air_plan_qty': '0',
         'reference': {'current_sales': 0, 'shortage_qty': 0}}]}))
    info = ok(planner.get(P + path + '/overview'))
    assert [info[key] for key in ('total_usd', 'total_eur', 'total_m3')] == ['140', '123.5', '0.125']


def test_legacy_partial_tables_update_original_columns_without_shortening_catalog(clients):
    planner = clients[0]
    _, batch, path = create_v4_draft(planner)
    install_reference()
    edit = load_workbook(BytesIO(example_book()))
    del edit['体积']
    for name, value in (('价格', 3), ('体积', 27500)):
        sheet = edit.create_sheet(name)
        sheet.append(['物料编码', name])
        sheet.append(['TEST-2', value])
    import_file(planner, path, workbook_bytes(edit))
    content = export_bytes(planner, batch['current_id'], scope='filtered', q='no match')
    saved = load_workbook(BytesIO(content))
    assert saved['价格']['M2'].value == 1 and saved['价格']['M3'].value == 3
    assert saved['价格']['N3'].value == '=M3*0.894'
    assert saved['体积']['AM2'].value == 27500 and saved['体积']['AM3'].value == 30000
    assert saved['体积']['BI4'].value == '原始范围'
    assert saved['价格'].max_row == saved['体积'].max_row == 5
    saved.close()
    info = ok(planner.get(P + path + '/overview'))
    assert info['total_usd'] == '36' and info['total_eur'] == '32.184'
