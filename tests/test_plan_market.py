"""Country corrections stay on the original plan, with current scopes and a confirmed preview."""
from io import BytesIO
from copy import deepcopy

from openpyxl import load_workbook
from sqlalchemy import select

from backend.db import Audit, Batch, SessionLocal, User, Version
from backend.plan_sources import workbook_scope
from test_api import P, claim, clients, current, post, ready
from test_order_execution import order, split
from test_plan_rename import details, rename
from test_planner_reference import ok
from test_v4_1217 import create_v4_draft, example_book, export_bytes, import_file


def grant(client, *codes):
    uid = ok(client.get(P + "/me"))["user"]["id"]
    with SessionLocal.begin() as db:
        db.get(User, uid).warehouses = list(codes)
    return uid


def body(plan, **extra):
    return dict(current_id=plan["current_id"], revision=plan["revision"], warehouse="ES_NSC", **extra)


def checked(client, url, data):
    preview = ok(post(client, url + "/country-preview", data))
    return preview, dict(data, confirmed=True, token=preview["token"])


def test_draft_owner_scope_rebind_snapshot_preserve_identity_and_audit(clients):
    p, r, a, s = clients
    b, v = ready(p)
    url = "/batches/" + b["id"]
    b = details(p, b)
    assert b["can_change_country"]
    params = body(b)
    assert not ok(p.get(P + url + "/countries", params=params))["destinations"]
    for actor in (p, r, s):
        assert post(actor, url + "/country-preview", params).status_code == 403
    grant(p, "UK_MAIN", "ES_NSC")
    options = ok(p.get(P + url + "/countries", params=params))
    target, = options["destinations"]
    assert target["market"] == "西班牙" and target["replace_snapshot"] and not target["transfer"]
    snapshot, = target["snapshots"]
    assert post(p, url + "/country-preview", dict(params, snapshot_id="wrong")).status_code == 422
    assert post(p, url + "/country-preview", dict(params, warehouse="UK_MAIN")).status_code == 422
    preview, data = checked(p, url, body(b, snapshot_id=snapshot["id"]))
    assert preview["pending"] == 0 and preview["rows"] == len(v["items"])
    assert post(p, url + "/country", dict(data, confirmed=False)).status_code == 422
    assert post(p, url + "/country", dict(data, snapshot_id=None)).status_code == 409
    for _ in range(2):
        result = ok(post(p, url + "/country", data, "move"))
        assert result["can_open"] and result["revision"] == b["revision"] + 1
    assert post(p, url + "/country", data).status_code == 409
    after = details(p, b)
    assert after["warehouse"] == "ES_NSC" and after["market_name"] == "西班牙"
    for field in ("number", "current_id", "title", "owner", "period", "version"):
        assert after[field] == b[field]
    with SessionLocal() as db:
        ver = db.get(Version, v["id"])
        assert ver.snapshot_id == snapshot["id"]
        for old, new in zip(v["items"], ver.items, strict=True):
            assert old["id"] == new["id"]
            for key in ("material_code", "sea_plan_qty", "air_plan_qty", "reason", "air_reason"):
                assert old["input"][key] == new["input"][key]
        event, = db.scalars(select(Audit).where(Audit.action == "更正计划国家")).all()
        assert event.detail["old_warehouse"] == "UK_MAIN" and event.detail["new_warehouse"] == "ES_NSC"
    assert post(p, "/versions/" + v["id"] + "/submit", {"revision": v["revision"]}).status_code == 409
    events = ok(p.get(P + "/versions/" + v["id"] + "/activity"))["items"]
    assert any(e["detail"].get("new_market") == "西班牙" for e in events)


def test_admin_transfer_clears_foreign_stock_and_checks_access(clients):
    p, r, a, s = clients
    b, v = ready(p)
    b = details(p, b)
    url = "/batches/" + b["id"]
    grant(a, "DE_NSC")
    assert a.get(P + url).status_code == 403
    sid = grant(s, "ES_NSC")
    targets = ok(a.get(P + url + "/countries", params=body(b)))["destinations"]
    spain = next(t for t in targets if t["code"] == "ES_NSC")
    assert sid in {u["id"] for u in spain["owners"]} and spain["transfer"]
    assert post(a, url + "/country-preview", body(b)).status_code == 422
    assert post(a, url + "/country-preview", body(b, owner_id=b["owner"])).status_code == 403
    preview, data = checked(a, url, body(b, owner_id=sid))
    assert preview["pending"] == len(v["items"]) and preview["transfer"]
    assert not ok(post(a, url + "/country", data))["can_open"]
    assert p.get(P + url).status_code == a.get(P + url).status_code == 403
    assert details(s, b)["owner"] == sid
    with SessionLocal() as db:
        ver = db.get(Version, v["id"])
        assert not ver.snapshot_id
        for line in ver.items:
            assert "on_hand_qty" not in line["input"] and line["result"]["basis_pending"]


def test_standard_name_optional_and_stale_preview_after_rename(clients):
    p, _, a, _ = clients
    grant(p, "UK_MAIN", "ES_NSC")
    b = ok(post(p, "/batches", dict(warehouse="UK_MAIN", period="2026-12",
                                    replenishment_type="常规", plan_date="2026-12-21")))
    url = "/batches/" + b["id"]
    b = details(p, b)
    preview, data = checked(p, url, body(b))
    assert preview["suggested_title"].startswith("常规-20261221-西班牙-")
    new = ok(post(p, url + "/country", dict(data, update_title=True)))
    assert new["title"] == preview["suggested_title"]
    b = details(p, b)
    _, data = checked(p, url, dict(body(b), warehouse="UK_MAIN"))
    ok(rename(a, b, "自定义名称"))
    assert post(p, url + "/country", data).status_code == 409


def test_snapshot_overrides_are_disclosed_but_plan_workbook_edits_survive(clients):
    p = clients[0]
    b, v = current(p)
    grant(p, "UK_MAIN", "ES_NSC")
    with SessionLocal.begin() as db:
        ver = db.get(Version, v["id"])
        rows = deepcopy(ver.items)
        rows[0]["input"].update(reference_origin="planner", on_hand_qty="111")
        rows[1]["input"].update(reference_origin="planner", on_hand_qty="222",
                                source={"job_id": "upload"}, plan_source={"job_id": "upload"})
        ver.items = rows
    url = "/batches/" + b["id"]
    preview, data = checked(p, url, body(details(p, b)))
    assert preview["reset_overrides"] == 1
    ok(post(p, url + "/country", data))
    with SessionLocal() as db:
        lines = db.get(Version, v["id"]).items
        assert "on_hand_qty" not in lines[0]["input"] and lines[1]["input"]["on_hand_qty"] == "222"


def test_admin_during_review_preserves_submitted_basis_and_return_rebinds(clients):
    p, r, a, _ = clients
    b, v = ready(p)
    grant(p, "UK_MAIN", "ES_NSC")
    url, path = "/batches/" + b["id"], "/versions/" + v["id"]
    ok(post(p, path + "/submit", {"revision": v["revision"]}))
    claim(r, path)
    b = details(p, b)
    assert not b["can_change_country"]
    assert post(p, url + "/country-preview", body(b)).status_code == 403
    with SessionLocal() as db:
        old = db.get(Version, v["id"])
    preview, data = checked(a, url, body(b))
    assert not preview["draft"] and not preview["unclaim"]
    ok(post(a, url + "/country", data))
    changed = details(p, b)
    assert changed["reviewer_id"] == b["reviewer_id"] and changed["updated_at"] == b["updated_at"]
    with SessionLocal() as db:
        ver = db.get(Version, v["id"])
        assert ver.items == old.items and ver.snapshot_id == old.snapshot_id
    ret = ok(post(r, path + "/return", dict(revision=changed["revision"], ids=[], reason="核对数量")))
    draft = details(p, b)
    assert draft["can_change_country"] and draft["state"] == "RETURNED"
    with SessionLocal() as db:
        assert db.get(Version, ret["version_id"]).snapshot_id is None


def test_ineligible_reviewer_released_and_cannot_take_ownership(clients):
    p, r, a, s = clients
    b, v = ready(p)
    url, path = "/batches/" + b["id"], "/versions/" + v["id"]
    ok(post(p, path + "/submit", {"revision": v["revision"]}))
    claim(r, path)
    b = details(p, b)
    rid = ok(r.get(P + "/me"))["user"]["id"]
    assert post(a, url + "/country-preview", body(b, owner_id=rid)).status_code == 409
    grant(r, "UK_MAIN")
    preview, data = checked(a, url, body(b, owner_id=grant(s, "ES_NSC")))
    assert preview["unclaim"]
    ok(post(a, url + "/country", data))
    assert details(s, b)["state"] == "SUBMITTED" and not details(s, b)["reviewer_id"]
    assert r.get(P + path).status_code == 403


def test_admin_moves_split_as_a_unit_without_reissuing_orders(clients):
    p, r, a, _ = clients
    url, vid, draft = split(p, r)
    grant(p, "UK_MAIN", "ES_NSC")
    b = ok(p.get(P + url))
    assert not b["can_change_country"] and b["current_id"] == draft
    assert post(p, url + "/country-preview", body(b)).status_code == 403
    path = url + "/orders"
    before = ok(p.get(P + path))
    _, stale = checked(a, url, body(b))
    line = dict(id=before["rows"][0]["id"], sea="2", air="0")
    ok(post(p, path, order(vid, 0, [line])))
    assert post(a, url + "/country", stale).status_code == 409
    placed = ok(p.get(P + path))
    preview, data = checked(a, url, body(b))
    assert preview["released"] == 45 and preview["ordered"] == 1
    ok(post(a, url + "/country", data))
    assert post(p, path, order(vid, 1, [line])).status_code == 409
    after = ok(p.get(P + path))
    assert after["totals"]["stamp"] != placed["totals"]["stamp"]
    for key in ("pending", "partial", "done", "total"):
        assert after["totals"][key] == placed["totals"][key]
    assert details(p, b)["warehouse"] == "ES_NSC"


def test_original_plan_workbook_stays_bound_after_correction(clients):
    p = clients[0]
    _, b, path = create_v4_draft(p)
    import_file(p, path, example_book())
    grant(p, "UK_MAIN", "ES_NSC")
    b = details(p, b)
    url = "/batches/" + b["id"]
    _, data = checked(p, url, body(b))
    ok(post(p, url + "/country", data))
    with SessionLocal() as db:
        line = db.get(Version, b["current_id"]).items[0]
        job_id = line["input"]["source"]["job_id"]
        assert workbook_scope(db, "ES_NSC", b["id"], job_id) == "UK_MAIN"
        assert workbook_scope(db, "ES_NSC", "unrelated", job_id) == "ES_NSC"
    book = load_workbook(BytesIO(export_bytes(p, b["current_id"])))
    assert {row[0].value for row in book["审核表"].iter_rows(min_row=2)} == {f"TEST-{i}" for i in range(2, 7)}
    book.close()
    copied = ok(post(p, url + "/copy", {"revision": details(p, b)["revision"]}))
    with SessionLocal() as db:
        assert workbook_scope(db, "ES_NSC", copied["id"], job_id) == "UK_MAIN"


def test_admin_can_correct_closed_plans_without_altering_history_or_copying_stock(clients):
    p, _, a, _ = clients
    b, v = current(p)
    grant(p, "UK_MAIN", "ES_NSC")
    url = "/batches/" + b["id"]
    for state, target in (("APPROVED", "ES_NSC"), ("REJECTED", "UK_MAIN"),
                          ("PARTIALLY_APPROVED", "ES_NSC"), ("VOID", "UK_MAIN")):
        with SessionLocal.begin() as db:
            db.get(Batch, b["id"]).state = state
            ver = db.get(Version, v["id"])
            ver.state = state
            original = (ver.items, ver.snapshot_id, ver.rule_id)
        params = dict(body(details(p, b)), warehouse=target)
        assert post(p, url + "/country-preview", params).status_code == 403
        _, data = checked(a, url, params)
        ok(post(a, url + "/country", data))
        after = details(p, b)
        assert after["state"] == state and after["warehouse"] == target
        with SessionLocal() as db:
            ver = db.get(Version, v["id"])
            assert (ver.items, ver.snapshot_id, ver.rule_id) == original
        if state == "APPROVED":
            copied = ok(post(p, url + "/copy", {"revision": after["revision"]}))
            with SessionLocal() as db:
                new = db.get(Version, copied["current_id"])
                assert not new.snapshot_id and all("on_hand_qty" not in row["input"] for row in new.items)
    ok(post(a, url + "/trash", dict(body(after), confirmed=True, expected_title=after["title"])))
    assert post(a, url + "/country-preview", body(after)).status_code == 404
