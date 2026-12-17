"""Reopen selected decisions without rewinding unrelated reviews."""

from copy import deepcopy

from backend.db import Audit, SessionLocal, Version
from test_api import P, claim, clients, post, ready
from test_split_review import ok
from test_work_records import report


def open_review(planner, reviewer):
    batch, draft = ready(planner)
    path = "/versions/" + draft["id"]
    ok(post(planner, path + "/submit", {"revision": draft["revision"]}))
    return batch, path, claim(reviewer, path)


def test_legacy_reopen_reports_only_recorded_count(clients):
    planner, reviewer, _, _ = clients
    batch, path, version = open_review(planner, reviewer)
    with SessionLocal.begin() as db:
        db.add(Audit(
            action="取消复审", batch_id=batch["id"], version_id=version["id"],
            user_id=version["reviewer_id"], warehouse=batch["warehouse"], detail={"count": 3},
        ))
    trail = ok(reviewer.get(P + path + "/material-trail"))["items"]
    event, = [item for item in trail if item["action"] == "取消复审"]
    assert event["affected_count"] == 3 and event["material_count"] == 0
    code = version["items"][0]["input"]["material_code"]
    by_code = ok(reviewer.get(P + path + "/material-trail", params={"material_code": code}))
    assert not any(item["action"] == "取消复审" for item in by_code["items"])


def test_reset_selected_part_of_bulk_save_and_rejection_preserves_audit_and_history(clients):
    planner, reviewer, _, _ = clients
    batch, path, start = open_review(planner, reviewer)
    rows = start["items"]
    approved = next(r["id"] for r in rows if r["approval_status"] == "APPROVED")
    exception = next(r["id"] for r in rows if r["approval_status"] == "EXCEPTION_APPROVED")
    other, rejected, pending = [r["id"] for r in rows if r["id"] not in (approved, exception)][:3]

    def act(kind, revision, **data):
        return ok(post(reviewer, path + "/" + kind, {"revision": revision, **data}))

    first = act("reviews", start["revision"], decision="APPROVED", ids=[approved, exception, other])
    last = act("reviews", first["revision"], decision="REJECTED", ids=[rejected], reason="待核实")
    before = {r["id"]: r for r in ok(reviewer.get(P + path))["items"]}
    selected = [approved, exception, rejected, pending]
    preview = ok(post(reviewer, path + "/review-summary", {"ids": selected, "decision": "RESET"}))
    assert (preview["reviewed"], preview["approved"], preview["exception"], preview["rejected"]) == (3, 1, 1, 1)
    assert preview["pending"] == 1 and preview["revision"] == last["revision"]
    assert set(preview["codes"]) == {before[rid]["input"]["material_code"] for rid in [approved, exception, rejected]}
    body = dict(revision=preview["revision"], ids=selected, decision="RESET", table_view={"filter": "pending"})
    result = ok(post(reviewer, path + "/reviews", body, "reset-selection"))
    retry = ok(post(reviewer, path + "/reviews", body, "reset-selection"))
    assert retry["revision"] == result["revision"]
    assert result["count"] == 3 and result["preserved"] == 1
    table = result["table"]
    assert table["total"] == len(rows) - 1 and table["summary"]["reviewed"] == 1
    assert table["review_groups"]["all"] == {"reviewed": 1, "pending": len(rows) - 1}
    assert table["undo"] == {"label": "取消复审", "count": 3}
    assert ok(reviewer.get(P + "/batches/" + batch["id"]))["summary"] == result["summary"]
    assert report(reviewer, "reviewer")["counts"]["review"] == 1
    remaining = {r["id"]: r for r in ok(reviewer.get(P + path))["items"]}
    # The table projection also carries a rendered decision. Both must return to their initial values.
    for row in rows:
        rid = row["id"]
        assert remaining[rid] == (row if rid in selected else before[rid])
    trail = ok(reviewer.get(P + path + "/material-trail"))["items"]
    event, = [item for item in trail if item["action"] == "取消复审"]
    assert event["affected_count"] == 3
    resets = ok(reviewer.get(P + path + "/material-trail", params={"event_id": event["event_id"]}))["items"]
    assert {item["row_id"] for item in resets} == {approved, exception, rejected}
    assert all(item["actor_role"] == "REVIEWER" and item["status"] == "PENDING" for item in resets)
    assert any(c["field"] == "decision.reason" and c["before"] == "待核实" for item in resets for c in item["changes"])
    undo = act("undo", result["revision"])
    assert {r["id"]: r for r in ok(reviewer.get(P + path))["items"]} == before
    assert report(reviewer, "reviewer")["counts"]["review"] == 4
    redo = act("redo", undo["revision"])
    assert {r["id"]: r for r in ok(reviewer.get(P + path))["items"]} == remaining
    assert report(reviewer, "reviewer")["counts"]["review"] == 1
    repeated = act("reviews", redo["revision"], decision="RESET", ids=selected)
    assert repeated["count"] == 0 and repeated["revision"] == redo["revision"]
    new = act("reviews", redo["revision"], decision="APPROVED", ids=[rejected])
    assert new["summary"]["reviewed"] == 2 and report(reviewer, "reviewer")["counts"]["review"] == 2


def test_reset_requires_current_claim_and_revision_and_cannot_reopen_a_release(clients):
    planner, reviewer, second, _ = clients
    _, path, start = open_review(planner, reviewer)
    ids = [row["id"] for row in start["items"]]
    saved = ok(post(reviewer, path + "/reviews", dict(ids=ids, revision=start["revision"], decision="APPROVED")))
    body = dict(ids=ids[:1], revision=saved["revision"], decision="RESET")
    preview = ok(post(reviewer, path + "/review-summary", {**body, "ids": ids}))
    assert preview["reviewed"] == len(ids) and len(preview["codes"]) == 3
    assert post(planner, path + "/reviews", body).status_code == 403
    assert post(second, path + "/reviews", body).status_code == 403
    assert post(reviewer, path + "/reviews", {**body, "revision": start["revision"]}).status_code == 409
    assert post(reviewer, path + "/reviews", {**body, "ids": [ids[0], "wrong-version"]}).status_code == 422
    assert post(reviewer, path + "/reviews", {**body, "ids": []}).status_code == 422
    target = ok(second.get(P + "/me"))["user"]["id"]
    moved = ok(post(reviewer, path + "/transfer", dict(revision=saved["revision"], reviewer_id=target)))
    body["revision"] = moved["revision"]
    assert post(reviewer, path + "/reviews", body).status_code == 403
    reopened = ok(post(second, path + "/reviews", body))
    assert reopened["count"] == 1 and reopened["summary"]["reviewed"] == len(ids) - 1
    snapshot = ok(second.get(P + path))["last_handoff"]["id"]
    assert ok(second.get(P + path + "/review-ledger", params={"handoff": snapshot}))["progress"]["pending"] == 0
    ok(post(second, path + "/finalize", {"revision": reopened["revision"]}))
    released = ok(second.get(P + path))
    assert released["state"] == "APPROVED"
    assert post(second, path + "/reviews", {**body, "revision": released["revision"]}).status_code == 409
    assert ok(second.get(P + path))["items"] == released["items"]


def test_reset_across_large_plan_windows_updates_persisted_decisions_and_counts(clients):
    planner, reviewer, _, _ = clients
    _, draft = ready(planner)
    path = "/versions/" + draft["id"]
    with SessionLocal.begin() as db:
        version = db.get(Version, draft["id"])
        rows = [deepcopy(version.items[0]) for _ in range(150)]
        for i, row in enumerate(rows):
            row["id"] = f"row-{i}"
            row["input"]["material_code"] = f"SKU-{i:03}"
        version.items = rows
    ok(post(planner, path + "/submit", {"revision": ok(planner.get(P + path))["revision"]}))
    revision = claim(reviewer, path)["revision"]
    saved = ok(post(reviewer, path + "/reviews", dict(ids=[r["id"] for r in rows], revision=revision, decision="APPROVED")))
    ids = ["row-0", "row-149"]
    reset = ok(post(reviewer, path + "/reviews", dict(ids=ids, decision="RESET", revision=saved["revision"])))
    assert reset["summary"]["reviewed"] == 148
    pending = ok(reviewer.get(P + path + "?filter=pending"))
    assert {r["id"] for r in pending["items"]} == set(ids)
    with SessionLocal() as db:
        version = db.get(Version, draft["id"])
        assert version.row_counts["reviewed"] == 148
        assert [r["id"] for r in version.items if r["decision"] is None] == ids
