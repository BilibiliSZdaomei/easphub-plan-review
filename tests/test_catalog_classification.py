from io import BytesIO
from zipfile import ZipFile

from openpyxl import load_workbook

from backend.catalog_data import compile_catalog_keywords
from backend.material_words import description_matcher
from backend.rules import default_package, match_material_type, upgrade_to_v3_1130, validate_package
from backend.template_assets import dated_v3_template


def sources(maintenance=(), fluids=(), accessories=()):
    return {
        'maintenance': [{'物料描述': name} for name in maintenance],
        'fluids': [{'物料描述': name} for name in fluids],
        'accessories': [{'备件名称 英文': name} for name in accessories],
    }


def standard():
    return upgrade_to_v3_1130(default_package('V3'))


def test_edits_propagate_by_description_and_deletions_remove_only_the_last_source():
    pkg = standard()
    before = sources(['甲制动液'], ['乙制动液'], ['云纹随行包'])
    first = compile_catalog_keywords(before, pkg['keywords'])
    assert '制动液' in first['maintenance'] and '云纹随行包' in first['manual']
    intermediate = sources([], ['乙制动液'], ['云纹随行包升级版'])
    second = compile_catalog_keywords(intermediate, first, previous_catalogs=before)
    assert '制动液' in second['maintenance']
    assert '云纹随行包' not in second['manual'] and '云纹随行包升级版' in second['manual']
    final = compile_catalog_keywords(sources(), second, previous_catalogs=intermediate)
    assert '制动液' not in final['maintenance'] and '云纹随行包升级版' not in final['manual']
    assert final['dangerous'] == first['dangerous'] == pkg['keywords']['dangerous']
    assert final['small'] == pkg['keywords']['small'] and final['no_stock'] == pkg['keywords']['no_stock']
    assert 'Maintenance' in final['maintenance']


def test_legacy_exclusions_and_unknown_rows_are_stable_across_unrelated_updates():
    pkg = standard()
    pkg['keywords']['manual'].remove('工作服')
    pkg['keywords']['manual'].append('仓库核定专用')
    before = sources([], [], ['总部工作服', '普通零部件'])
    after = sources([], ['轻型冷却液'], ['总部工作服', '普通零部件', '订制绘本', '工具'])
    after['accessories'][2]['物料编码'] = 'Z-CODE'
    pkg['keywords'] = compile_catalog_keywords(after, pkg['keywords'], previous_catalogs=before)
    assert all(term not in pkg['keywords']['manual'] for term in ('工作服', '普通零部件', '工具', 'Z-CODE'))
    assert '仓库核定专用' in pkg['keywords']['manual'] and '订制绘本' in pkg['keywords']['manual']
    hit, _ = match_material_type({'material_code': 'OTHER', 'material_name': '二期订制绘本'}, pkg)
    assert hit['manual'] == ['订制绘本']
    miss, _ = match_material_type({'material_code': 'Z-CODE', 'material_name': '普通零部件'}, pkg)
    assert not miss['manual']
    assert not match_material_type({'material_name': '燃油泵'}, pkg)[0]['maintenance']
    assert not validate_package(pkg)


def test_large_and_empty_catalogs_reach_the_last_row_of_the_excel_template_and_engine():
    pkg = standard()
    pkg['keywords']['maintenance'] = []
    pkg['keywords']['manual'] = [f'物料专有型号 {i:03d}' for i in range(160)]
    assert not validate_package(pkg)
    old = default_package('V3')
    old['keywords'] = pkg['keywords']
    assert validate_package(old)
    assert description_matcher(['甲乙', '甲', '甲乙丙', 'AbC'])('甲乙丙ABC') == ['甲乙', '甲', '甲乙丙', 'AbC']
    assert match_material_type({'material_name': '物料专有型号 159'}, pkg)[0]['manual'] == ['物料专有型号 159']
    blob = dated_v3_template('2026-12', package=pkg)
    with ZipFile(BytesIO(blob)) as archive:
        formulas = archive.read('xl/worksheets/sheet1.xml')
        assert b'$I$3:$I$3' in formulas and b'$J$3:$J$162' in formulas and b'$J$3:$J$102' not in formulas
    book = load_workbook(BytesIO(blob), read_only=True)
    try:
        assert book['Review Logic']['J162'].value == '物料专有型号 159' and book['Review Logic']['I3'].value is None
    finally:
        book.close()
