"""A label belongs to a plan, not to an approval or a line-edit revision."""
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import select

from backend.db import Audit, Batch, SessionLocal, User, Version
from test_api import P, clients, current, post, ready
from test_planner_dashboard import batch_for
from test_planner_reference import ok


def rename(client, plan, title, key=None, **extra):
    data = dict(current_id=plan["current_id"], expected_title=plan["title"], title=title)
    return post(client, "/batches/" + plan["id"] + "/rename", {**data, **extra}, key)


def details(client, plan):
    return ok(client.get(P + "/batches/" + plan["id"]))


def test_editable_plan_title_and_audit_survive_undo_and_replay(clients):
    planner, reviewer, admin, other = clients
    b, v = ready(planner)
    path = "/versions/" + v["id"]
    b = batch_for(planner, b)
    assert b["can_rename"] and details(planner, b)["can_rename"]
    for actor in (reviewer, other):
        assert rename(actor, b, "无权改名").status_code == 403
    for _ in range(2):
        result = ok(rename(planner, b, "  英国仓 · 冬季补货  ", "label"))
        assert result == {"id": b["id"], "title": "英国仓 · 冬季补货"}
    assert rename(planner, b, "同键改写", "label").status_code == 409
    assert rename(admin, b, "过期页面").status_code == 409
    after = details(planner, b)
    for field in ("number", "owner", "warehouse", "period", "current_id", "state", "revision", "updated_at"):
        assert after[field] == b[field]
    assert after["title"] == batch_for(planner, b)["title"] == result["title"]
    assert any(row["id"] == b["id"] for row in ok(planner.get(P + "/batch-page",
               params={"view": "plans", "search": "冬季补货"}))["rows"])
    assert ok(rename(planner, after, after["title"])) == result
    events = ok(planner.get(P + path + "/activity"))["items"]
    event, = [e for e in events if e["action"] == "修改计划名称"]
    assert (event["detail"]["old_title"], event["detail"]["new_title"]) == (b["title"], after["title"])
    snapshot = ok(planner.get(P + path))
    assert snapshot["items"] == v["items"] and snapshot["revision"] == v["revision"]
    ok(post(planner, path + "/undo", {"revision": v["revision"]}))
    assert details(planner, b)["title"] == result["title"]


def test_submit_locks_owner_until_return_and_admin_can_rename_during_review(clients):
    planner, reviewer, admin, _ = clients
    b, v = ready(planner)
    path = "/versions/" + v["id"]
    sent = ok(post(planner, path + "/submit", {"revision": v["revision"]}))
    assert not batch_for(planner, b)["can_rename"] and not details(planner, b)["can_rename"]
    assert rename(planner, b, "迟交改名").status_code == 403
    assert rename(reviewer, b, "复审员尝试改名").status_code == 403
    assert details(admin, b)["can_rename"]
    ok(rename(admin, b, "待领取改名"))
    claimed = ok(post(reviewer, path + "/claim", {"revision": sent["revision"]}))
    actual = details(planner, b)
    assert actual["state"] == "IN_REVIEW" and not actual["can_rename"]
    assert not details(reviewer, b)["can_rename"]
    assert rename(planner, actual, "复审中").status_code == 403
    ok(rename(admin, actual, "复审中更正"))
    new = details(planner, b)
    assert new["updated_at"] == actual["updated_at"] and new["reviewer_id"] == actual["reviewer_id"]
    assert new["title"] == "复审中更正" and new["revision"] == claimed["revision"]
    ok(post(reviewer, path + "/return", dict(revision=claimed["revision"], ids=[], reason="核对数量")))
    draft = details(planner, b)
    assert draft["can_rename"] and draft["state"] == "RETURNED" and draft["current_id"] != v["id"]
    assert rename(planner, new, "早期版本").status_code == 409
    ok(rename(planner, draft, "退回后修改"))
    assert details(admin, b)["title"] == "退回后修改"
    assert details(planner, b)["version"] == 2


def test_cross_warehouse_admin_only_changes_metadata_and_recycle_boundary(clients):
    planner, _, admin, _ = clients
    b, _ = current(planner)
    path = "/batches/" + b["id"]
    manager_id = ok(admin.get(P + "/me"))["user"]["id"]
    with SessionLocal.begin() as db:
        manager = db.get(User, manager_id)
        manager.warehouses = ["ES_NSC"]
    assert admin.get(P + path).status_code == 403
    entry = next(i for i in ok(admin.get(P + "/plan-management")) if i["id"] == b["id"])
    title = "跨仓更名"
    assert ok(rename(admin, entry, title)) == {"id": b["id"], "title": title}
    assert admin.get(P + path).status_code == 403
    assert admin.get(P + "/versions/" + entry["current_id"]).status_code == 403
    assert batch_for(planner, b)["title"] == title
    data = dict(confirmed=True, current_id=b["current_id"], revision=b["revision"])
    assert post(admin, path + "/trash", dict(**data, expected_title=b["title"])).status_code == 409
    ok(post(admin, path + "/trash", dict(**data, expected_title=title)))
    for actor in (planner, admin):
        assert rename(actor, {**b, "title": title}, "回收站").status_code == 404
    with SessionLocal() as db:
        event = db.scalar(select(Audit).where(Audit.batch_id == b["id"], Audit.action == "修改计划名称"))
        assert event.detail["actor_role"] == "ADMIN" and event.detail["new_title"] == title


def test_closed_plans_remain_frozen_while_name_is_corrected(clients):
    planner, _, admin, _ = clients
    b, v = current(planner)
    for state in ("APPROVED", "PARTIALLY_APPROVED", "REJECTED", "VOID"):
        with SessionLocal.begin() as db:
            db.get(Batch, b["id"]).state = state
            db.get(Version, v["id"]).state = state
        actual = details(planner, b)
        assert not actual["can_rename"] and rename(planner, actual, "越权").status_code == 403
        title = "=" + state + " 更正"
        ok(rename(admin, actual, title))
        after = details(planner, b)
        assert (after["title"], after["state"], after["revision"]) == (title, state, actual["revision"])
        if state == "APPROVED":
            blob = planner.get(P + "/versions/" + v["id"] + "/review-ledger.xlsx")
            assert blob.status_code == 200
            book = load_workbook(BytesIO(blob.content))
            cell = book["记录范围"]["B3"]
            assert cell.value == title and cell.data_type == "s"
            book.close()


def test_blank_invalid_oversized_and_untrusted_titles(clients):
    planner, _, admin, _ = clients
    b, _ = current(planner)
    for bad in (None, False, [], 123, "  ", "\n计划", "a\x00b", "物" * 121):
        assert rename(planner, b, bad).status_code == 422
    assert rename(planner, b, "正确", expected_title=None).status_code == 422
    assert rename(planner, b, "正确", current_id="no-such-version").status_code == 409
    ok(rename(admin, b, "物" * 120, state="APPROVED", owner="forged"))
    after = details(planner, b)
    assert after["title"] == "物" * 120 and after["owner"] == b["owner"] and after["state"] == "DRAFT"
