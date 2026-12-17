from io import BytesIO
from urllib.parse import unquote
from zipfile import ZipFile

from openpyxl import load_workbook

from backend.rules import default_package, upgrade_to_v3_1130
from backend.template_assets import dated_v3_template
from test_api import P, clients
from test_plan_reference import check_sheets, install_reference
from test_template_1217 import TABS
from test_v4_1211 import create_v4_draft


def test_template_sizes_preserve_formulas_and_full_reference_sheets(clients):
    planner = clients[0]
    _, batch, _ = create_v4_draft(planner)
    original = install_reference()
    for rows, lang in ((100, 'zh'), (500, 'en'), (1000, 'zh'), (2000, 'en')):
        params = dict(kind='v3', version_id=batch['current_id'], rows=rows, lang=lang)
        response = planner.get(P + '/template', params=params)
        assert response.status_code == 200
        assert str(rows) in unquote(response.headers['content-disposition'])
        book = check_sheets(response.content, original)
        last = rows + 1
        sheet = book['审核表']
        assert book.sheetnames == TABS and all(s.sheet_state == 'visible' for s in book)
        assert sheet.max_row == last
        assert sheet.auto_filter.ref == f'A1:AT{last}'
        assert sheet[f'AS{last}'].data_type == sheet[f'AI{last}'].data_type == 'f'
        assert 'COUNTBLANK' in sheet[f'AI{last}'].value
        assert '分类计算' not in ''.join(str(c.value) for c in sheet[last])
        assert book['说明']['A5'].value == '原版说明最后一行'
        assert book['Review Logic']['J37'].value is None and book['Review Logic']['J72'].value
        assert '$J$72' in sheet[f'AN{last}'].value
        assert [s.dimensions for s in book.worksheets[1:6]] == ['A1:A5','A1:J72','A1:E21','A1:N18','A1:O1099']
        assert 'B2:B9' in book['保养件清单'].merged_cells
        assert book['油液清单'].column_dimensions['A'].width == 28
        assert book['用品精品清单'].row_dimensions[2].height == 33
        assert book['用品精品清单']['O1099'].value == '末行-2'
        with ZipFile(BytesIO(response.content)) as archive:
            assert f'$AT${last}</definedName>'.encode() in archive.read('xl/workbook.xml')
        book.close()


def test_quantity_templates_resize_validation_and_reject_other_sizes(clients):
    planner = clients[0]
    for rows, lang in ((500, 'zh'), (100, 'en'), (1000, 'en'), (2000, 'zh'), (None, 'zh')):
        params = dict(kind='plan', lang=lang)
        if rows is not None:
            params['rows'] = rows
        response = planner.get(P + '/template', params=params)
        assert response.status_code == 200
        book = load_workbook(BytesIO(response.content))
        last = (rows or 10000) + 1
        assert book.active.max_row == last
        assert str(book.active.data_validations.dataValidation[0].sqref) == f'E2:E{last}'
        assert book['填写示例'].max_row == 19
        book.close()
    for rows in (-1, 0, 15, 50, 200, 2001):
        for kind in ('plan', 'v3', 'v4'):
            response = planner.get(P + '/template', params=dict(kind=kind, rows=rows))
            assert response.status_code == 422


def test_v3_sizes_leave_original_template_available():
    for package in (default_package('V3'), upgrade_to_v3_1130(default_package('V3'))):
        small = dated_v3_template('2026-12', package=package, rows=100)
        full = dated_v3_template('2026-12', package=package)
        for data, last in ((small, 101), (full, 2001)):
            book = load_workbook(BytesIO(data), read_only=True)
            assert book.active.max_row == last
            if '分类计算' in book:
                assert book['分类计算'].max_row == last
            book.close()
