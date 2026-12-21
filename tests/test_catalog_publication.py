from copy import deepcopy

from sqlalchemy import select

from backend.catalog_store import CATALOG_COLUMNS, export_sheet, parse_sheet, read_sheets, replace_sheet
from backend.db import CatalogDraft, Rule, SessionLocal, User, Version
from backend.services import active_rule
from backend.standard_1130 import publish_v3_1130
from test_api import P, clients, post


def test_catalog_search_export_and_change_details_across_pages(clients):
    planner, reviewer, admin, _ = clients
    columns = [*CATALOG_COLUMNS['fluids'], '包装数']
    original = [{'SKU': f'{i:04}', '物料描述': f'Probe oil {i}', '包装数': i, '是否启用': False}
                for i in range(60)]
    original.append({'SKU': '0001', '物料描述': 'Retained duplicate', '包装数': 7})
    with SessionLocal.begin() as db:
        publish_v3_1130(db.connection())
        source_id = active_rule(db, 'UK_MAIN').id
        replace_sheet(db, source_id, 'fluids', columns, original)
        for kind in ('maintenance', 'accessories'):
            replace_sheet(db, source_id, kind, CATALOG_COLUMNS[kind], [])

    source = P + '/catalogs/' + source_id + '/fluids'
    find = {'q': ' pROBE ', 'page_size': 25}
    page = reviewer.get(source, params={**find, 'page': 3}).json()
    assert (page['matched'], page['total'], len(page['rows'])) == (60, 61, 10)
    anchor = page['rows'][2]['id']
    assert reviewer.get(source, params={**find, 'anchor_id': anchor}).json()['page'] == 3
    download = reviewer.get(source + '/export.xlsx', params={'q': find['q'], 'revision': page['revision']})
    headers, values = parse_sheet(download.content, 'fluids')
    assert headers == columns and [r['SKU'] for r in values] == [r['SKU'] for r in original[:-1]]
    assert type(values[0]['包装数']) is int and values[0]['是否启用'] is False
    assert len(parse_sheet(reviewer.get(source+'/export.xlsx').content, 'fluids')[1]) == 61
    assert parse_sheet(reviewer.get(source+'/export.xlsx', params={'q': 'absent'}).content, 'fluids') == (columns, [])

    draft = post(reviewer, '/catalogs/'+source_id+'/draft', {}).json()
    path = '/catalogs/'+draft['id']
    edited = [{**original[1], '包装数': 99, '是否启用': True}, *original[28:],
              {'SKU': '0099', '物料描述': 'Replacement oil'}]
    book = export_sheet('fluids', columns, [{'values': row} for row in edited])
    files = {'file': ('replacement.xlsx', book)}
    preview = reviewer.post(P+path+'/fluids/import/preview', files=files).json()
    assert (preview['added'], preview['updated'], preview['removed']) == (1, 1, 27)
    detailed = preview['changes']
    assert detailed['updated'][0]['description'] == 'Probe oil 1'
    assert detailed['updated'][0]['line'] == 2 and detailed['updated'][0]['code'] == '0001'
    assert {f['column']: (f['before'], f['after']) for f in detailed['updated'][0]['fields']} == {
        '包装数': (1, 99), '是否启用': (False, True)}
    assert detailed['removed'][-1]['code'] == '0027' and detailed['removed'][-1]['line'] == 29
    revision = reviewer.post(P+path+'/fluids/import', files=files, data={
        'revision': preview['revision'], 'sha256': preview['sha256']}).json()['revision']
    moved = reviewer.get(P+path+'/fluids', params={**find, 'page': 3, 'anchor_id': anchor}).json()
    assert moved['page'] == 2 and moved['rows'][0]['id'] == anchor
    summary = post(admin, path+'/impact', {'revision': revision}).json()
    assert summary['sheets']['fluids'] == {'before':61,'after':35,'added':1,'updated':1,'removed':27}
    markets = admin.get(P+'/warehouses').json()
    assert [w['market'] for w in markets] == ['NL','UK','HU','DE','IT','FR','ES','PL','CH','SE','UZ']
    assert summary['warehouses'] == [w['code'] for w in markets]
    url = P+path+'/impact/fluids'
    params = {'change':'removed','revision':revision,'page_size':25}
    assert planner.get(url, params=params).status_code == 403
    for action in ('added','updated','removed'):
        left = admin.get(url, params={**params,'change':action}).json()['rows']
        right = admin.get(url, params={**params,'change':action,'page':2}).json()['rows']
        # A newly imported row gets its persistent ID on apply. Preview identities include the same source line and code.
        omit_id = lambda rows: [{k:v for k,v in row.items() if k != 'id'} for row in rows]
        assert omit_id(left+right) == omit_id(detailed[action])
        if action != 'added':
            assert [r['id'] for r in left+right] == [r['id'] for r in detailed[action]]
    assert post(admin, path+'/fluids/rows', {'values': {'物料描述':'later'}, 'revision':revision}).status_code == 200
    assert admin.get(url, params=params).status_code == 409
    assert reviewer.get(P+path+'/fluids/export.xlsx', params={'revision':revision}).status_code == 409


def test_catalog_publish_is_separate_scope_safe_and_preserves_old_plans(clients):
    planner, reviewer, admin, _ = clients
    with SessionLocal.begin() as db:
        publish_v3_1130(db.connection())
        pinned = {v.id: (v.rule_id, deepcopy(v.items)) for v in db.scalars(select(Version))}
        source_id = active_rule(db, 'UK_MAIN').id
        reviewer_id = db.scalar(select(User.id).where(User.username == 'test_reviewer'))
        all_codes = db.get(User, reviewer_id).warehouses
        db.get(User, reviewer_id).warehouses = ['UK_MAIN']

    url = f'/catalogs/{source_id}/draft'
    assert post(planner, url, {}).status_code == 403
    assert post(reviewer, url, {}).status_code == 403
    with SessionLocal.begin() as db:
        db.get(User, reviewer_id).warehouses = all_codes
    draft = post(reviewer, url, {}).json()
    assert post(admin, url, {}).json()['id'] == draft['id']
    path = '/catalogs/' + draft['id']
    previous_standard = post(admin, '/rules', {'source_id': source_id}).json()
    assert post(admin, '/rules', {'source_id': draft['id']}).status_code == 409
    revision = draft['revision']
    for kind, values in [('maintenance', {'物料描述':'测试滤芯'}), ('fluids', {'物料描述':'新配方甲型润滑液'}),
                         ('accessories', {'备件名称 英文':'测试帽子'})]:
        partial = post(admin, path+'/impact', {'revision': revision}).json()
        assert not partial['can_publish'] and kind in partial['missing_sheets']
        added = post(reviewer, path+'/'+kind+'/rows', {'values': values, 'revision': revision})
        assert added.status_code == 200, added.text
        revision = added.json()['revision']
    assert admin.patch(P+'/rules/'+draft['id'], json={'revision': revision, 'package': draft['package']}).status_code == 409
    preview = post(admin, path+'/impact', {'revision': revision}).json()
    assert preview['can_publish'] and set(preview['warehouses']) == set(all_codes)
    assert preview['rows'] > 0 and all(s['added'] == 1 for s in preview['sheets'].values())
    assert post(admin, path+'/publish', {'revision': revision, 'preview_token': 'outdated'}).status_code == 409
    payload = {'revision': revision, 'preview_token': preview['preview_token']}
    published = post(admin, path+'/publish', payload, 'publish-catalog-test')
    assert published.status_code == 200, published.text
    assert post(admin, path+'/publish', payload, 'publish-catalog-test').json() == published.json()
    assert '新配方甲型润滑液' in published.json()['package']['keywords']['maintenance']
    with SessionLocal() as db:
        assert not db.get(Rule, source_id).active and not db.get(CatalogDraft, source_id)
        assert all(active_rule(db, w).id == draft['id'] for w in all_codes)
        assert pinned == {v.id: (v.rule_id, v.items) for v in db.scalars(select(Version))}
        snap = next(v.snapshot_id for v in db.scalars(select(Version)) if v.snapshot_id)
    # A rule parameters draft opened earlier must not silently revert the new lists.
    trial = post(admin, '/rules/'+previous_standard['id']+'/dry-run',
                 {'revision': previous_standard['revision'], 'snapshot_id': snap})
    assert trial.status_code == 409
    copy = post(admin, '/rules', {'source_id': draft['id']}).json()
    with SessionLocal() as db:
        assert read_sheets(db, copy['id']) == read_sheets(db, draft['id'])
    next_draft = post(admin, path+'/draft', {}).json()
    unchanged = post(admin, '/catalogs/'+next_draft['id']+'/impact', {'revision': next_draft['revision']}).json()
    assert not unchanged['can_publish'] and unchanged['changed'] == 0
