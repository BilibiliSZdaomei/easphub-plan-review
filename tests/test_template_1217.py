"""Synthetic private installation. No production part numbers or prices in tests."""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import pytest
from openpyxl import Workbook, load_workbook

from backend import reference_archive, template_1217, v4_sources
from backend.db import SessionLocal, V4Source
from backend.rules import default_package
from backend.template_assets import dated_v3_template
from test_api import clients, P

TABS = ['审核表', '说明', 'Review Logic', '保养件清单', '油液清单', '用品精品清单', '价格', '体积']


@lru_cache(maxsize=1)
def original():
    book = Workbook()
    book.active.title = TABS[0]
    book.active['A2'] = '不得外带的原计划'
    for title in TABS[1:]:
        book.create_sheet(title)
    book['说明']['A1'] = '数据说明：'
    book['说明']['A5'] = '原版说明最后一行'
    rules = book['Review Logic']
    rules['D1'] = '关键词与参数表'
    rules['A24'], rules['G27'], rules['H27'] = '审核逻辑历史说明', '销量趋势阈值', 0.5
    for i, word in enumerate(default_package('V4')['keywords']['manual'], 3):
        rules.cell(i if i < 37 else i + 1, 10, word)
    for n, (title, rows, cols) in enumerate(zip(TABS[3:6], (21, 18, 1099), (5, 14, 15))):
        sheet = book[title]
        sheet['A1'], sheet['A2'] = '原版表头', f'示例-{n}'
        sheet.cell(rows, cols, f'末行-{n}')
        sheet.column_dimensions['A'].width = 28
        sheet.row_dimensions[2].height = 33
    book['保养件清单'].merge_cells('B2:B9')
    for s, col, field in [('价格', 13, '价格'), ('体积', 39, '体积')]:
        book[s]['A1'], book[s]['A2'] = '物料编码', 'DEMO'
        book[s].cell(1, col, field)
        book[s].cell(2, col, 25)
    book['价格']['N1'], book['体积']['AZ1'], book['体积']['BI1'] = 'EUR', '不可运输方式', '范围'
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()


@lru_cache(maxsize=1)
def layout():
    blob = original()
    with patch.object(template_1217, "ORIGINAL_SHA256", sha256(blob).hexdigest()):
        return template_1217.extract_layout(blob)


def download_1217(period, lang, package, rows=2000):
    source = SimpleNamespace(archive=reference_archive.extract(original()), overrides=None)
    return dated_v3_template(period, lang, package, source, rows=rows, layout=layout())


def test_untrusted_or_uninitialized_source_cannot_issue_partial_template(clients):
    with pytest.raises(ValueError, match='原版'):
        template_1217.extract_layout(original())
    with pytest.raises(ValueError, match='不完整'):
        dated_v3_template('2026-12', package=default_package('V4'))
    planner = clients[0]
    response = planner.get(P + '/template?kind=v4&warehouse=UK_MAIN&rows=100')
    assert response.status_code == 409 and '重新初始化' in response.json()['detail']
    with SessionLocal.begin() as db:
        v4_sources.store(db, (template_1217.LAYOUT_ID, layout(), 0))
    assert planner.get(P + '/template?kind=v4&warehouse=UK_MAIN&rows=100').status_code == 409


def test_desktop_backfills_layout_without_changing_existing_reference(clients, tmp_path, monkeypatch):
    from scripts.import_v4_reference import install_desktop_reference
    blob = original()
    key = reference_archive.archive_id(v4_sources.SOURCE_1217)
    (tmp_path / '计划审核逻辑V4-1217.xlsx').write_bytes(blob)
    with SessionLocal.begin() as db:
        v4_sources.store(db, (key, b'previous tables', 1))
        install_desktop_reference(db, tmp_path)
        assert not db.get(V4Source, template_1217.LAYOUT_ID)
        monkeypatch.setattr(template_1217, 'ORIGINAL_SHA256', sha256(blob).hexdigest())
        install_desktop_reference(db, tmp_path)
        install_desktop_reference(db, tmp_path)
        assert db.get(V4Source, key).payload == b'previous tables'
        assert db.get(V4Source, template_1217.LAYOUT_ID).payload


def test_approved_changes_preserve_notes_lists_and_exact_matches():
    package = default_package('V4')
    package['keywords']['maintenance'] = []
    package['keywords']['manual'] = [f'类别{i}' for i in range(160)]
    package['overrides'] = {'0007': 'normal', 'a"&<b': 'small'}
    package['params']['sales_trend_ratio'] = 0.25
    data = download_1217('2026-12', 'zh', package, rows=100)
    with ZipFile(BytesIO(data)) as archive:
        assert not any('不得外带的原计划'.encode() in archive.read(n) for n in archive.namelist())
        assert not any(b'TargetMode="External"' in archive.read(n) for n in archive.namelist() if n.endswith('.rels'))
    book = load_workbook(BytesIO(data))
    assert book.sheetnames == TABS
    logic = book['Review Logic']
    assert logic['A24'].value == '审核逻辑历史说明' and logic['H27'].value == 0.25
    assert logic['I3'].value is None and logic['J162'].value == '类别159'
    assert logic.max_column == 10 and book.active.max_column == 46
    assert '$J$162' in book.active['AN101'].value
    assert '_PlanCodes0' in book.active['AL2'].value and 'EXACT(' in book.active['AJ2'].value
    assert 'a""&<b' in book.defined_names['_PlanCodes1'].attr_text
    assert book['用品精品清单']['O1099'].value == '末行-2'
    book.close()
