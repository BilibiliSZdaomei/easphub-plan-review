"""Synthetic order execution under a split, without a connection to any ERP."""
from datetime import datetime, timezone
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import delete

from backend.db import SessionLocal
from backend.models import OrderRound
from test_api import P, claim, clients, post
from test_optimization import bound, create_v4_draft, fifty
from test_planner_reference import ok


def split(p, r):
    pkg, batch, path = create_v4_draft(p)
    draft = ok(p.get(P + path))
    job = bound(p, draft, fifty(pkg), "fifty.xlsx")
    saved = ok(post(p, job + "/commit", dict(version_id=draft["id"], revision=draft["revision"], mode="replace")))
    ok(post(p, path + "/submit", {"revision": saved["revision"]}))
    ver = claim(r, path)
    rows = ok(r.get(P + path, params={"page_size": 100}))["items"]
    ids = sorted(rows, key=lambda x: x["input"]["material_code"])
    staged = ok(post(r, path + "/reviews", dict(revision=ver["revision"],
               ids=[x["id"] for x in ids[:45]], decision="APPROVED")))
    url = "/batches/" + batch["id"]
    assert p.get(P + url + "/orders").status_code == 404
    rejected = ok(post(r, path + "/reviews", dict(revision=staged["revision"],
                  ids=[x["id"] for x in ids[45:]], decision="REJECTED")))
    closed = ok(post(r, path + "/return", dict(revision=rejected["revision"], mode="release_approved")))
    return url, draft["id"], closed["version_id"]


def order(ver, rev, lines):
    return dict(kind="record", version_id=ver, revision=rev, order_date=datetime.now(timezone.utc).date().isoformat(),
                reference="PO-123", lines=lines)


def excel(p, url, tag, ver=""):
    result = p.get(P + url + "/pending.xlsx", params=dict(stamp=tag, version_id=ver))
    assert result.status_code == 200
    book = load_workbook(BytesIO(result.content), read_only=True, data_only=True)
    header, *rows = book.active.values
    assert header[-1] == '特殊物料标签' and header[6:8] == ('待下单海运量', '待下单空运量')
    assert ('_V' if ver else '_All_') in result.headers['content-disposition']
    book.close()
    return {row[3]: (row[2], row[6], row[7]) for row in rows}


def test_order_export_partial_and_reversal_are_separate_from_review(clients):
    p, r, _, other = clients
    url, original, draft = split(p, r)
    path = url + "/orders"
    before = ok(p.get(P + path))
    stamp = before["totals"]["stamp"]
    assert before["totals"]["pending"] == len(before["rows"]) == 45
    assert len(excel(p, url, stamp)) == 45
    assert ok(p.get(P + path)) == before
    assert other.get(P + path).status_code == 403
    assert other.get(P + url + "/pending.xlsx?stamp=" + stamp).status_code == 403
    assert not ok(r.get(P + path))["can_edit"]
    a, b = before["rows"][:2]
    items = [dict(id=a["id"], sea="6", air="0"), dict(id=b["id"], sea="2", air="0")]
    body = order(original, 0, items)
    assert post(r, path, body).status_code == 403
    assert post(p, path, dict(body, version_id=draft)).status_code == 404
    for changes in [[items[0]] * 2, [items[0], dict(items[1], sea="7")], [dict(items[0], air="1")],
                    [dict(items[0], sea="-1")], [dict(items[0], sea="0")], [dict(items[0], id="invalid")]]:
        assert post(p, path, dict(body, lines=changes)).status_code in (409, 422)
    assert not ok(p.get(P + path))["history"]
    result = ok(post(p, path, body, key="batch-record"))
    assert ok(post(p, path, body, key="batch-record")) == result
    assert post(p, path, body).status_code == 409
    assert p.get(P + url + "/pending.xlsx?stamp=" + stamp).status_code == 409
    current = ok(p.get(P + path))
    assert (current["totals"]["done"], current["totals"]["partial"], current["totals"]["pending"]) == (1, 1, 43)
    pending = excel(p, url, current["totals"]["stamp"])
    assert len(pending) == 44 and a["code"] not in pending and pending[b["code"]] == (1, 4, 0)
    assert current["history"][0]["reference"] == "PO-123"
    assert post(p, path, order(original, 1, [dict(items[1], sea="5")])).status_code == 409
    ok(post(p, path, order(original, 1, [dict(items[1], sea="4")])))
    undo = dict(kind="undo", version_id=original, revision=2, record_id=result["id"], note="错单")
    ok(post(p, path, undo))
    assert post(p, path, dict(undo, revision=3)).status_code == 409
    after = ok(p.get(P + path))
    assert len(after["history"]) == 3 and after["history"][0]["reverses"] == result["id"]
    assert after["history"][0]["note"] == "错单"
    pending = excel(p, url, after["totals"]["stamp"])
    assert pending[a["code"]] == (1, 6, 0) and pending[b["code"]] == (1, 2, 0)
    assert ok(p.get(P + url))["released_count"] == 45
    assert ok(p.get(P + "/versions/" + draft))["total"] == 5


def test_new_release_never_reorders_prior_lines(clients):
    p, r = clients[:2]
    url, original, draft = split(p, r)
    before = ok(p.get(P + url + "/orders"))
    ok(post(p, url + "/orders", order(original, 0, [
        dict(id=row["id"], sea=row["sea"], air=row["air"]) for row in before["rows"]])))
    after = ok(p.get(P + url + "/orders"))
    assert after["totals"]["done"] == 45
    path = "/versions/" + draft
    current = ok(p.get(P + path))
    edits = [dict(id=x["id"], values={"sea_plan_qty": "5", "air_plan_qty": "2",
             "reason_code": "特殊物料", "reason": "核实需求", "air_reason": "急件"}) for x in current["items"]]
    saved = ok(p.patch(P + path + "/items", json={"revision": current["revision"], "changes": edits}))
    ok(post(p, path + "/submit", {"revision": saved["revision"]}))
    signed = claim(r, path)
    for row in signed["items"]:
        signed = ok(post(r, path + "/reviews", dict(revision=signed["revision"], ids=[row["id"]],
                         decision="APPROVED", air_confirmed=True, reason="已核对运输限制")))
    ok(post(r, path + "/finalize", {"revision": signed["revision"]}))
    new = ok(p.get(P + url + "/orders"))
    assert new["version_id"] == draft and new["totals"]["latest"]["total"] == 5
    assert new["totals"]["done"] == 45 and new["totals"]["pending"] == 5
    assert set(excel(p, url, new["totals"]["stamp"]).values()) == {(2, 5, 2)}
    row = new["rows"][0]
    ok(post(p, url + "/orders", order(draft, 0, [dict(id=row["id"], sea="0", air="1")])))
    current = ok(p.get(P + url + "/orders"))
    assert excel(p, url, current["totals"]["stamp"], draft)[row["code"]] == (2, 5, 1)
    summary = next(x for x in ok(p.get(P + "/batches")) if x["id"] == url.split("/")[-1])
    assert summary["orders"] == current["totals"]


def test_old_releases_require_explicit_reconciliation(clients):
    p, r = clients[:2]
    url, version, _ = split(p, r)
    with SessionLocal.begin() as db:
        db.execute(delete(OrderRound).where(OrderRound.version_id == version))
    old = ok(p.get(P + url + "/orders"))
    assert old["totals"]["unknown"] == 45 and old["totals"]["pending"] == 0
    assert p.get(P + url + "/pending.xlsx?stamp=" + old["totals"]["stamp"]).status_code == 409
    row = old["rows"][0]
    ok(post(p, url + "/orders", order(version, 0, [dict(id=row["id"], sea="6", air="0")])))
    data = dict(kind="verify", version_id=version, revision=1)
    assert post(p, url + "/orders", data).status_code == 422
    ok(post(p, url + "/orders", dict(data, confirm_remaining=True)))
    new = ok(p.get(P + url + "/orders"))
    assert new["totals"]["done"] == 1 and new["totals"]["pending"] == 44
    assert row["code"] not in excel(p, url, new["totals"]["stamp"])


@pytest.mark.parametrize("qty,status", [("0", "zero"), ("?", "invalid"), ("50%", "invalid")])
def test_bad_and_zero_units_do_not_create_orders(qty, status):
    from backend.orders import material_rows
    from types import SimpleNamespace
    version = SimpleNamespace(items=[dict(id="r", input=dict(material_code="ABC", sea_plan_qty=qty, air_plan_qty=0),
                                          decision=dict(status="APPROVED", adjusted_plan=10), result={})])
    row, = material_rows(version, [], True)
    assert row["state"] == status


def test_orders_follow_plan_recycle_and_restore_without_touching_review(clients):
    from backend.models import OrderEntry
    from test_plan_bin import apply, batch_for, bin_for, confirm, empty_request, move_path, restore_path

    planner, reviewer, admin, _ = clients
    url, vid, _ = split(planner, reviewer)
    batch = {"id": url.split("/")[-1]}
    before = batch_for(planner, batch)
    path = url + "/orders"
    rid = ok(planner.get(P + path))["rows"][0]["id"]
    saved = ok(post(planner, path, order(vid, 0, [dict(id=rid, sea="3", air="0")])))
    current = batch_for(planner, batch)
    assert current["orders"]["partial"] == 1
    for field in ("revision", "summary", "current_id", "state", "updated_at"):
        assert current[field] == before[field]
    apply(admin, move_path(batch), confirm(current))
    assert planner.get(P + path).status_code == 404
    assert post(planner, path, order(vid, 1, [dict(id=rid, sea="3", air="0")])).status_code == 404
    apply(admin, restore_path(batch), bin_for(admin)["items"][0])
    restored = ok(planner.get(P + path))
    assert restored["rows"][0]["left_sea"] == "3" and restored["history"][0]["id"] == saved["id"]
    apply(admin, move_path(batch), confirm(batch_for(planner, batch)))
    apply(admin, "/plan-bin/empty", empty_request(bin_for(admin)))
    with SessionLocal() as db:
        assert db.get(OrderEntry, saved["id"]) is None
        assert db.get(OrderRound, vid) is None
