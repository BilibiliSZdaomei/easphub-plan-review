from io import BytesIO
from urllib.parse import unquote
from zipfile import ZipFile

from openpyxl import load_workbook

from backend.rules import default_package, upgrade_to_v3_1130
from backend.template_assets import dated_v3_template
from test_api import P, clients
from test_plan_reference import check_sheets, install_reference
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
        assert sheet.max_row == book['分类计算'].max_row == last
        assert sheet.auto_filter.ref == f'A1:AT{last}'
        assert sheet[f'AS{last}'].data_type == book['分类计算'][f'C{last}'].data_type == 'f'
        assert f'{rows:,}' in book['填写说明']['B16'].value
        assert '10,000' in book['填写说明']['B16'].value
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
