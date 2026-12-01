from hashlib import sha256

from sqlalchemy import select

from backend.catalog_store import CATALOG_COLUMNS, export_sheet, parse_sheet, reconcile
from backend.db import CatalogDraft, Rule, SessionLocal
from backend.rules import upgrade_to_v3_1130, default_package
from test_api import P, clients


def test_catalog_access_edit_import_and_revision(clients):
    planner, reviewer, admin, _ = clients
    with SessionLocal.begin() as db:
        pkg = upgrade_to_v3_1130(default_package())
        for ident, state in [('source-test', 'PUBLISHED'), ('draft-test', 'DRAFT'), ('ordinary-test', 'DRAFT')]:
            db.add(Rule(id=ident, name=ident, scope='WAREHOUSE', scope_code='UK_MAIN', state=state,
                        active=(ident == 'source-test'), creator='test', package=pkg))
        db.flush()
        db.add(CatalogDraft(source_id='source-test', draft_id='draft-test'))

    url = P + '/catalogs/draft-test/fluids'
    row = {'SKU': '0001', '物料描述': '测试油液', '备注': '=a literal, not a formula'}
    edited = {**row, '备注': '=修改'}
    assert planner.get(url).status_code == 403
    assert admin.get(P + '/catalogs/draft-test').json()['can_edit']
    for read_only in ('source-test', 'ordinary-test'):
        assert reviewer.post(P + f'/catalogs/{read_only}/fluids/rows',
                             json={'revision': 1, 'values': row}).status_code == 409
    added = reviewer.post(url + '/rows', json={'revision': 1, 'values': row})
    assert added.status_code == 200, added.text
    row_id = added.json()['row']['id']
    assert added.json()['revision'] == 2
    assert reviewer.patch(url + '/rows/' + row_id, json={'revision': 1, 'values': edited}).status_code == 409
    assert reviewer.get(url, params={'q': '0001', 'page_size': 1}).json()['rows'][0]['id'] == row_id
    assert reviewer.get(url, params={'q': 'missing'}).json()['matched'] == 0
    body = reviewer.get(url + '/export.xlsx').content
    _, values = parse_sheet(body, 'fluids')
    assert values[0]['备注'] == row['备注'] and values[0]['SKU'] == '0001'
    # Optional columns and values stay attached to the same material after a replace.
    columns = [*CATALOG_COLUMNS['fluids'], '新增列']
    edited['新增列'] = 13
    body = export_sheet('fluids', columns, [{'values': edited}])
    files = {'file': ('复审维护.xlsx', body)}
    params = {'revision': 2, 'sha256': sha256(body).hexdigest()}
    assert reviewer.post(url + '/import', files=files, data=params).status_code == 409
    assert reviewer.post(url + '/import/preview', files=files).json()['updated'] == 1
    assert reviewer.post(url + '/import/preview', files=files).status_code == 200
    assert admin.post(url + '/import', files=files, data=params).status_code == 409
    assert reviewer.post(url + '/import', files=files, data=params).json()['revision'] == 3
    assert reviewer.post(url + '/import', files=files, data=params).status_code == 409
    item = reviewer.get(url).json()['rows'][0]
    assert item['id'] == row_id and item['values']['新增列'] == 13
    assert reviewer.patch(url + '/rows/' + row_id, json={'revision': 3, 'values': {'备注': '新'}}).json()['revision'] == 4
    assert admin.request('DELETE', url + '/rows/' + row_id, json={'revision': 4}).json()['total'] == 0
    with SessionLocal() as db:
        assert db.scalar(select(Rule.revision).where(Rule.id == 'source-test')) == 1
        assert db.scalar(select(Rule.revision).where(Rule.id == 'draft-test')) == 5
    with SessionLocal.begin() as db:
        db.get(Rule, 'source-test').active = False
    assert reviewer.get(url).status_code == 200
    assert reviewer.post(url + '/rows', json={'revision': 5, 'values': row}).status_code == 409
    assert reviewer.post(url + '/import/preview', files=files).status_code == 409


def test_preserve_exact_duplicate_before_matching_changed_material():
    first = {'SKU': 'S', '物料描述': '一'}
    second = {'SKU': 'S', '物料描述': '二'}
    old = [{'id': 'first', 'values': first}, {'id': 'second', 'values': second}]
    rows, diff = reconcile('fluids', old, [{'SKU': 'S', '物料描述': '三'}, first])
    assert [r['id'] for r in rows] == ['second', 'first']
    assert (diff['updated'], diff['added'], diff['removed']) == (1, 0, 0)
