"""End-to-end V4-1217 checks with synthetic material data."""
from io import BytesIO

from openpyxl import Workbook, load_workbook

from backend import v4
from backend.db import SessionLocal, Version
from backend.rules import calculate, default_package, validate_package
from test_template_1217 import download_1217
from test_api import P, claim, clients, post
from test_dms import publish
from test_export_layout import export_bytes, workbook_bytes
from test_optimization import bound
from test_planner_reference import ok
from test_quantity_rounds import amounts, review, submit, table
from test_v4_1211 import case, create_v4_draft


def test_sales_trend_breakpoints_and_old_versions():
    for three, six, expected in (
        (0, 0, '无销量'), (1, 0, '增加50%以上'), (15, 10, '增加50%以上'),
        (1, '0.666666666666667', '增加50%以上'), (14, 10, '增加'),
        (10, 10, '持平'), (9, 10, '减少'), (5, 10, '减少50%以上'),
        (0, 1, '减少50%以上'),
    ):
        assert v4.sales_trend(three, six) == expected
    row, rule = case(avg_sales_3m=5, avg_sales_6m=4, v4_lookup=[None, None, '否'])
    assert row['result']['sales_trend'] == '增加'
    assert row['result']['air_allowed'] == '否'
    for revision in (v4.FIRST_REVISION, v4.ZERO_REVISION):
        old = {**rule.package, 'v4_revision': revision, 'params': dict(rule.package['params'])}
        old['params'].pop(v4.TREND_RATIO)
        assert not validate_package(old)
        result = calculate(row['input'], old)
        assert 'sales_trend' not in result and 'air_allowed' not in result
    for invalid in (0, -0.5, 1.1):
        rule.package['params'][v4.TREND_RATIO] = invalid
        assert validate_package(rule.package)
    rule.package['params'][v4.TREND_RATIO] = 0.25
    assert not validate_package(rule.package)
    assert calculate(row['input'], rule.package)['sales_trend'] == '增加25%以上'
    blob = download_1217('2026-12', 'zh', rule.package)
    book = load_workbook(BytesIO(blob), read_only=True)
    assert book['Review Logic']['H27'].value == 0.25
    assert '25%' in book.active['N2'].value
    assert 'AIR' in book.active['AD2'].value
    book.close()


def test_upgrade_preserves_pinned_rules_and_legacy_lookup():
    from sqlalchemy import create_engine, select, update
    from sqlalchemy.orm import Session
    from backend import standard_1211, standard_1217, v4_sources
    from backend.db import Audit, Base, Rule, RuleCatalog, V4Source

    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    rules = Rule.__table__
    with engine.begin() as conn:
        old_id = standard_1211.publish(conn, 'migration-0022')
        old = conn.scalar(select(rules.c.package).where(rules.c.id == old_id))
        old['params']['high_price_usd'] = 320
        conn.execute(update(rules).where(rules.c.id == old_id).values(package=old))
        conn.execute(RuleCatalog.__table__.insert().values(rule_id=old_id, kind='small',
                                                          columns=['A'], rows=[['TEST']]))
        conn.execute(Audit.__table__.insert().values(id=standard_1217.MARKER, user_id=standard_1217.ACTOR,
                                                     action=standard_1217.PENDING, detail={}))
        for _ in range(2):
            standard_1217.apply_pending_indicators(conn)
    with Session(engine) as db:
        active = db.scalars(select(Rule).where(Rule.active.is_(True))).one()
        assert active.id != old_id and v4.has_indicators(active.package)
        assert active.package['params']['high_price_usd'] == 320
        assert active.package['params'][v4.TREND_RATIO] == 0.5
        assert db.get(Rule, old_id).package == old
        assert db.scalar(select(RuleCatalog.rows).where(RuleCatalog.rule_id == active.id)) == [['TEST']]
        digest = active.package['v4_source']
        assert digest == v4_sources.SOURCE_1217
        old_key = v4_sources.BASELINE_SOURCE
        _, blob = v4_sources.pack({'x': ['200', '30']})
        db.add(V4Source(id=old_key, material_count=1, payload=blob))
        db.flush()
        test = {'material_code': 'X', 'v4_lookup': ['30', '12', '否']}
        result = v4_sources.basis(test, active)
        assert result == dict(fob_usd='200', unit_cm3='30', air_allowed='否', air_source='workbook')
        assert v4_sources.resolved_digest(db, digest) == old_key
        _, blob = v4_sources.pack({'x': ['200', '30', '是']})
        v4_sources.store(db, (digest, blob, 1))
        assert v4_sources.basis(test, active)['air_allowed'] == '是'
        assert v4_sources.resolved_digest(db, digest) == digest
    engine.dispose()


def example_book():
    raw = download_1217('2026-12', 'zh', default_package('V4'), rows=100)
    template = load_workbook(BytesIO(raw), read_only=True)
    header = next(template.active.values)
    template.close()
    out = Workbook()
    sheet = out.active
    sheet.title = '审核表'
    sheet.append(header)
    for i, sales in enumerate(([0,0,0,2,2,2], [1]*6, [2,2,2,0,0,0], [0]*6, [2,2,2,3,3,3]), 2):
        for col, value in dict(A=f'TEST-{i}', B='普通部件', F='A', H=12000, I=5000, N='手填',
                               U=0, V=0, W=0, X=0, Y=0.01, Z=6, AA=8, AB=10, AC=2, AD='手填').items():
            sheet[col+str(i)] = value
        for col, value in enumerate(sales, 15):
            sheet.cell(i, col, value)
    vol = out.create_sheet('体积')
    for i, (code, restriction) in enumerate((
        ('物料编码', '不可运输方式'), ('test-2', 'SEA, air'), ('TEST-2', 'SEA'),
        ('TEST-3', None), ('TEST-4', 'ROAD'),
    ), 1):
        vol['A'+str(i)] = code
        vol['AZ'+str(i)] = restriction
    return workbook_bytes(out)


def import_file(p, path, blob):
    draft = ok(p.get(P + path))
    job = bound(p, draft, blob, 'review.xlsx')
    return ok(post(p, job + '/commit', dict(version_id=draft['id'], revision=draft['revision'], mode='replace')))


def test_planner_export_keeps_review_notes_separate_from_plan_notes(clients):
    p, r = clients[:2]
    _, batch, path = create_v4_draft(p)
    vid = batch['current_id']
    source = load_workbook(BytesIO(example_book()))
    source.active['AT2'] = '活动备货'
    import_file(p, path, workbook_bytes(source))
    report = ok(p.get(P + path + '/confirmation'))
    ok(post(p, path + '/submit', dict(revision=ok(p.get(P + path))['revision'], issue_hash=report['issue_hash'])))

    def exported(**options):
        book = load_workbook(BytesIO(export_bytes(p, vid, **options)))
        sheet = book['审核表']
        headers = [c.value for c in sheet[1]]
        assert headers[45:47] == ['计划备注', '复审备注']
        assert headers.count('复审备注') == 1 and not sheet.column_dimensions['AU'].hidden
        assert headers[-1] == '特殊物料标签' and sheet.auto_filter.ref == sheet.dimensions
        rows = {row[0].value: row for row in sheet.iter_rows(min_row=2)}
        book.close()
        return rows

    pending = exported(scope='filtered', filter='pending')
    assert len(pending) == 5
    assert [pending['TEST-2'][i].value for i in (41, 45, 46)] == ['待复审', '活动备货', None]
    columns = ok(post(p, path + '/table', {}))['columns']
    assert [(c['label'], c['english'], c['sheet']) for c in columns if c['key'] == 'review_note'] == [
        ('复审备注', 'Review note', True)]
    signed = claim(r, path)
    target = table(r, path)['TEST-2']
    ok(post(r, path + '/reviews', dict(revision=signed['revision'], ids=[target['id']],
                                      decision='REJECTED', reason='=核对在途数量')))
    rows = exported()
    assert [rows['TEST-2'][i].value for i in (41, 45, 46)] == ['不批准', '活动备货', '=核对在途数量']
    assert rows['TEST-2'][46].data_type == 's' and rows['TEST-3'][46].value is None
    assert set(exported(scope='filtered', filter='pending')) == set(pending) - {'TEST-2'}
    assert exported(scope='filtered', filter='reviewed')['TEST-2'][46].value == '=核对在途数量'
    assert not exported(scope='filtered', q='NO_MATCH')


def test_eligibility_filter_export_and_reimport(clients):
    p, r = clients[:2]
    publish(r, ('dms.csv', ('物料编码,DMS备件名称,不可运输方式\nTEST-3,测试三,AIR\n'
                            'TEST-5,测试五,Air\n').encode('utf-8-sig')))
    _, _, path = create_v4_draft(p)
    import_file(p, path, example_book())
    submit(p, r, path)
    rows = table(r, path)
    assert [rows['TEST-'+str(i)]['table_values']['air_allowed'] for i in range(2, 7)] == [
        '否', '是', '是', '否', '无数据']
    assert [rows['TEST-'+str(i)]['table_values']['sales_trend'] for i in range(2, 7)] == [
        '增加50%以上', '持平', '减少50%以上', '无销量', '增加']
    assert ok(post(r, path+'/table', {'air_allowed': {'values': ['否']}}))['total'] == 2
    assert ok(post(r, path+'/table', {'sales_trend': {'values': ['增加50%以上']}}))['total'] == 1
    with SessionLocal() as db:
        material = next(x for x in db.get(Version, path.split('/')[-1]).items
                        if x['input']['material_code'] == 'TEST-5')
        assert material['result']['v4_basis']['air_source'] == 'dms'
        assert material['input']['source']['adapter'] == 'PLAN-V4-1217'
    done = review(r, path, [x['id'] for x in rows.values()], 'REJECTED')
    ret = ok(post(r, path + '/return', dict(revision=done['revision'])))
    draft = '/versions/' + ret['version_id']
    content = export_bytes(p, ret['version_id'])
    cached = load_workbook(BytesIO(content), data_only=True)
    assert cached.active['N2'].value == '增加50%以上'
    assert cached.active['AD2'].value == '否'
    # The uploaded file has no styles. Both derived values and formulas retain the template palette.
    for key in 'K L M N AD AE AF AG AH AI AJ AK AL AM AN AO AS'.split():
        assert cached.active[key+'1'].fill.fgColor.value == 'FF245D89', key
        for index in (2, 6):
            assert cached.active[key+str(index)].fill.fgColor.value == 'FFE2F1FF', key
    for key in ('AB','AC','AQ','AR'):
        assert cached.active[key+'2'].fill.fgColor.value != 'FFE2F1FF'
    cached.close()
    edit = load_workbook(BytesIO(content))
    sheet = edit.active
    assert [c.value for c in sheet[1][42:46]] == ['海运调整后数量', '空运调整后数量', '调整后是否同意', '计划备注']
    assert sheet['AU1'].value == '复审备注' and sheet['AU2'].value == '核对'
    assert '上轮退回原因' in sheet['AU2'].comment.text
    sheet['AU2'] = '手改内容不能覆盖原复审意见'
    # A previously downloaded workbook may contain an obsolete or incorrect total.
    sheet.insert_cols(45)
    sheet['AS1'] = '下单总数量'
    sheet['AD2'], sheet['AQ2'], sheet['AR2'], sheet['AS2'] = '是', 4, 0, 999
    sheet['AR3'] = 1
    import_file(p, draft, workbook_bytes(edit))
    submit(p, r, draft)
    rows = table(r, draft)
    assert rows['TEST-2']['table_values']['air_allowed'] == '否'
    assert rows['TEST-2']['table_values']['sales_trend'] == '增加50%以上'
    assert amounts(rows['TEST-2']) == ['10', '2', '4', '0', '4']
    assert amounts(rows['TEST-3'])[-2:] == ['1', '11']
    out = load_workbook(BytesIO(export_bytes(r, ret['version_id'])), read_only=True, data_only=True)
    assert '下单总数量' not in [c.value for c in out.active[1]]
    assert [c.value for c in out.active[1]].count('复审备注') == 1
    assert out.active['AU2'].value == '核对'
    revised = {row[0]: row[42:44] for row in out.active.iter_rows(min_row=2, values_only=True)}
    assert revised['TEST-2'] == (4, 0) and revised['TEST-3'] == (None, 1)
    out.close()
