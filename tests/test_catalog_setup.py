from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest

from backend import catalog_setup as setup, template_1217 as tpl, v4_sources as vs
from backend.catalog_store import CATALOG_COLUMNS, CATALOG_NAMES, DESCRIPTIONS, save_sheet, sheet_data
from backend.db import Audit, CatalogDraft, Rule, RuleCatalog, SessionLocal, V4Source
from backend.reference_archive import archive_id
from backend.rules import default_package
from scripts.import_v4_reference import install_supplement
from test_api import clients, P


def add_rule(db, name="active-test", *, active=True, state="PUBLISHED"):
    rule = Rule(id=name, name=name, scope="WAREHOUSE", scope_code="UK_MAIN", creator="test",
                active=active, state=state, package=default_package("V4"))
    db.add(rule)
    db.flush()
    return rule


def synthetic_layout(monkeypatch):
    from openpyxl import Workbook
    book = Workbook()
    book.active.title = tpl.TABS[0]
    for title in tpl.TABS[1:]:
        book.create_sheet(title)
    for kind, title in CATALOG_NAMES.items():
        book[title].append(list(CATALOG_COLUMNS[kind]))
        book[title].append(["Test-" + kind if col == DESCRIPTIONS[kind] else None
                            for col in CATALOG_COLUMNS[kind]])
    out = BytesIO()
    book.save(out)
    monkeypatch.setattr(tpl, "ORIGINAL_SHA256", sha256(out.getvalue()).hexdigest())
    blob = tpl.extract_layout(out.getvalue())
    with ZipFile(BytesIO(blob)) as ref:
        digest = sha256(b"".join(sha256(ref.read(name)).digest() for name in setup.PARTS))
    monkeypatch.setattr(setup, "LAYOUT_DIGEST", digest.hexdigest())
    monkeypatch.setattr(setup, "is_reference_catalogs", lambda sheets: all(len(s) == 1 for s in sheets.values()))
    return blob


def test_new_source_repairs_lists_once_and_exposes_pages(clients, monkeypatch):
    blob = synthetic_layout(monkeypatch)
    with SessionLocal.begin() as db:
        rule = add_rule(db)
        original = deepcopy(rule.package)
        vs.store(db, (tpl.LAYOUT_ID, blob, 0))
        assert setup.restore_catalogs(db)
        rows = {k: sheet_data(db, rule.id, k) for k in CATALOG_NAMES}
        assert setup.restore_catalogs(db) == []
        assert rows == {k: sheet_data(db, rule.id, k) for k in CATALOG_NAMES}
        assert rule.package == original and rule.revision == 1
    admin = clients[2]
    endpoint = P + "/catalogs/active-test"
    assert admin.get(endpoint).json()["counts"] == dict.fromkeys(CATALOG_NAMES, 1)
    for kind in CATALOG_NAMES:
        body = admin.get(endpoint + "/" + kind).json()
        assert body["rows"][0]["values"][DESCRIPTIONS[kind]] == "Test-" + kind


def test_preserve_manual_edits_drafts_explicit_empty_and_predecessor_ids(clients, monkeypatch):
    blob = synthetic_layout(monkeypatch)
    with SessionLocal.begin() as db:
        old = add_rule(db, "older", active=False)
        rule = add_rule(db)
        draft = add_rule(db, "editing", state="DRAFT", active=False)
        db.add(CatalogDraft(source_id=rule.id, draft_id=draft.id))
        db.merge(Audit(id=setup.CURRENT, action="启用 V4-1217", user_id="test",
                       detail={"rule_versions": {old.id: rule.id}}))
        vs.store(db, (tpl.LAYOUT_ID, blob, 0))
        saved = [{"id": "p1", "values": {"物料描述": "人工维护"}}]
        save_sheet(db, old.id, "fluids", ["物料描述"], saved)
        save_sheet(db, rule.id, "maintenance", ["物料描述"], [])
        save_sheet(db, draft.id, "fluids", ["物料描述"], [{"id": "temp", "values": {"物料描述": "草稿"}}])
        save_sheet(db, rule.id, "accessories", ["备件名称 英文"], [{"id": "edit", "values": {"备件名称 英文": "Edited"}}])
        db.flush()
        setup.restore_catalogs(db)
        assert sheet_data(db, rule.id, "fluids")[1] == saved
        assert sheet_data(db, rule.id, "maintenance")[1] == []
        assert sheet_data(db, rule.id, "accessories")[1][0]["id"] == "edit"
        assert sheet_data(db, draft.id, "fluids")[1][0]["id"] == "temp"
        assert db.query(RuleCatalog).filter_by(rule_id=draft.id).count() == 1
        assert db.query(RuleCatalog).filter_by(rule_id=old.id).count() == 1


def test_reject_untrusted_or_unusable_supplement_without_writes(clients, monkeypatch):
    blob = synthetic_layout(monkeypatch)
    with SessionLocal.begin() as db:
        add_rule(db)
        with pytest.raises(ValueError, match="校验"):
            install_supplement(db, blob[:12])
        with pytest.raises(ValueError, match="原实例"):
            install_supplement(db, blob)
        assert db.get(V4Source, tpl.LAYOUT_ID) is None
        assert setup.restore_catalogs(db) == []


def test_check_only_then_one_time_install_keeps_prior_prices(clients, monkeypatch):
    blob = synthetic_layout(monkeypatch)
    digest, packed = vs.pack({"DEMO": [1, 2, True]})
    import scripts.import_v4_reference as installer
    monkeypatch.setattr(installer, "SOURCE_1217", digest)
    archive = BytesIO()
    with ZipFile(archive, "w") as out:
        for name in ("价格.xml", "体积.xml"):
            out.writestr(name, b"<sheet/>")
    with SessionLocal.begin() as db:
        add_rule(db)
        vs.store(db, (digest, packed, 1))
        vs.store(db, (archive_id(digest), archive.getvalue(), 1))
        install_supplement(db, blob, check=True)
        assert db.get(V4Source, tpl.LAYOUT_ID) is None
        install_supplement(db, blob)
        install_supplement(db, blob)
        assert db.get(V4Source, archive_id(digest)).payload == archive.getvalue()
        assert db.get(V4Source, digest).payload == packed
        assert db.query(RuleCatalog).filter_by(rule_id="active-test").count() == 3
