"""The queue, archived files and undo history all follow the same deletion boundary."""
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.api import app
from backend.db import (
    Audit, Batch, Job, MaterialEvent, NotificationEvent, SessionLocal, User, Version, WorkflowMail,
)
from backend.models import ReviewVisit
from backend.jobs import run_job
from backend.review_reminders import scan_due
from test_api import P, clients, current, post, ready
from test_history_scope import batch_ids, sign_in
from test_planner_dashboard import batch_for, check_rate
from test_workflow_outbox import apply


def move_path(b):
    return "/batches/" + b["id"] + "/trash"


def confirm(b):
    return dict(confirmed=True, revision=b["revision"], current_id=b["current_id"])


def bin_for(client):
    res = client.get(P + "/plan-bin")
    assert res.status_code == 200, res.text
    return res.json()


def empty_request(data):
    return {"confirmed": True, "token": data["token"], "count": len(data["items"])}


def restore_path(b):
    return "/plan-bin/" + b["id"] + "/restore"


def test_private_trash_blocks_links_files_and_cached_forms(clients):
    p, r, a, s = clients
    b, v = ready(p)
    b = batch_for(p, b)
    version = "/versions/" + v["id"]
    assert b["can_delete"]
    file = apply(p, "/exports", {"version_id": v["id"]})["id"]
    run_job(file)
    url = "/jobs/" + file + "/download"
    assert p.get(P + url).status_code == 200
    for actor in (r, s):
        assert post(actor, move_path(b), confirm(b)).status_code == 403
    for flag in (False, "true", None):
        assert post(p, move_path(b), {**confirm(b), "confirmed": flag}).status_code == 422
    assert post(p, move_path(b), {**confirm(b), "revision": 0}).status_code == 409
    for _ in range(2):
        apply(p, move_path(b), confirm(b), "once")
    for actor in (p, a):
        assert b["id"] not in batch_ids(actor)
        for suffix in ("/batches/" + b["id"], version, version + "/review-head", url):
            assert actor.get(P + suffix).status_code in (403, 404), suffix
        assert post(actor, "/exports", {"version_id": v["id"]}).status_code == 404
    assert post(p, version + "/submit", {"revision": v["revision"]}).status_code == 404
    data = bin_for(p)
    item, = data["items"]
    assert item["state"] == "DRAFT" and not data["shared"]
    for actor in (s, a, r):
        assert not bin_for(actor)["items"]
        assert post(actor, restore_path(b), item).status_code == 404
        assert post(actor, "/plan-bin/empty", empty_request(data)).status_code == 409
    assert apply(p, restore_path(b), item)["state"] == "DRAFT"
    assert p.get(P + version).json()["items"] == v["items"]
    assert p.get(P + url).status_code == 200
    assert post(p, move_path(b), confirm(b)).status_code == 409
    apply(p, move_path(b), confirm(batch_for(p, b)))
    assert post(p, restore_path(b), item).status_code == 409
    assert post(p, "/plan-bin/empty", empty_request(data)).status_code == 409
    assert apply(p, "/plan-bin/empty", empty_request(bin_for(p)))["count"] == 1
    with SessionLocal() as db:
        assert db.get(Job, file) is db.get(Version, v["id"]) is db.get(Batch, b["id"]) is None
        assert not db.scalar(select(MaterialEvent).where(MaterialEvent.batch_id == b["id"]))
    assert batch_ids(s)


def test_admin_shared_bin_cross_warehouse_and_redelete(clients):
    p, _, a, s = clients
    b, _ = current(p)
    other, _ = current(s)
    assert p.get(P + "/plan-management").status_code == 403
    apply(p, move_path(b), confirm(b))
    apply(p, restore_path(b), bin_for(p)["items"][0])
    with SessionLocal.begin() as db:
        manager = db.scalar(select(User).where(User.username == "europe_planner"))
        manager.roles, manager.warehouses = ["ADMIN"], ["ES_NSC"]
    with TestClient(app) as colleague:
        sign_in(colleague, "europe_planner")
        assert b["id"] not in batch_ids(colleague)
        index = colleague.get(P + "/plan-management").json()
        entry = next(row for row in index if row["id"] == b["id"])
        assert "items" not in entry and "summary" not in entry
        apply(colleague, move_path(b), confirm(entry))
        shared = bin_for(a)
        assert shared == bin_for(colleague) and shared["shared"]
        assert not bin_for(p)["items"]
        item, = shared["items"]
        assert item["deleted_by"] == manager.name
        apply(a, restore_path(b), item)
        assert b["id"] in batch_ids(p)
        assert colleague.get(P + "/batches/" + b["id"]).status_code == 403
        apply(a, move_path(b), confirm(batch_for(p, b)))
        original = empty_request(bin_for(colleague))
        apply(a, move_path(other), confirm(other))
        assert post(colleague, "/plan-bin/empty", original).status_code == 409
        updated = empty_request(bin_for(colleague))
        assert post(a, "/plan-bin/empty", {**updated, "confirmed": False}).status_code == 422
        assert apply(colleague, "/plan-bin/empty", updated)["count"] == 2
        assert not bin_for(a)["items"] and not batch_ids(s)


def test_active_returned_and_approved_preserve_history_until_purge(clients):
    p, reviewer, admin, s = clients
    b, draft = ready(p)
    path = "/versions/" + draft["id"]
    ids = [r["id"] for r in draft["items"]]
    sent = apply(p, path + "/submit", {"revision": draft["revision"]})
    submitted = batch_for(p, b)
    assert not submitted["can_delete"]
    assert post(p, move_path(b), confirm(submitted)).status_code == 403
    claimed = apply(reviewer, path + "/claim", {"revision": sent["revision"]})
    progress = apply(reviewer, path + "/reviews", {"revision": claimed["revision"], "ids": ids[:-1],
                                                   "decision": "APPROVED"})
    assert post(admin, move_path(b), confirm(submitted)).status_code == 409
    live = batch_for(p, b)
    assert not live["can_delete"]
    with SessionLocal.begin() as db:
        db.add(ReviewVisit(id="visit", version_id=draft["id"], day=date.today(), build=1, sequence=1, totals={}))
        db.add(WorkflowMail(id="test", event_id="event", recipient_id=b["owner"], kind="REMINDER",
                            warehouse=b["warehouse"], batch_id=b["id"], version_id=draft["id"],
                            payload={}, state="QUEUED"))
    later = datetime.now(timezone.utc) + timedelta(hours=49)
    assert scan_due(later) == 1
    apply(admin, move_path(b), confirm(live))
    assert scan_due(later + timedelta(days=3)) == 0
    assert b["id"] not in batch_ids(reviewer)
    with SessionLocal() as db:
        assert db.get(WorkflowMail, "test").state == "CANCELLED"
    assert post(reviewer, path + "/finalize", {"revision": progress["revision"]}).status_code == 404
    apply(admin, restore_path(b), bin_for(admin)["items"][0])
    assert scan_due(later + timedelta(days=3)) == 0
    resumed = batch_for(p, b)
    assert resumed["summary"] == live["summary"] and resumed["reviewer_id"] == live["reviewer_id"]
    reviewed = apply(reviewer, path + "/reviews", {"revision": resumed["revision"], "ids": ids[-1:],
                                                  "decision": "REJECTED"})
    back = apply(reviewer, path + "/return", {"revision": reviewed["revision"], "mode": "release_approved"})
    returned = batch_for(p, b)
    assert returned["state"] == "RETURNED" and not returned["can_delete"]
    assert post(p, move_path(b), confirm(returned)).status_code == 403
    apply(admin, move_path(b), confirm(returned))
    apply(admin, restore_path(b), bin_for(admin)["items"][0])
    second = "/versions/" + back["version_id"]
    submitted = apply(p, second + "/submit", {"revision": batch_for(p, b)["revision"]})
    claimed = apply(reviewer, second + "/claim", {"revision": submitted["revision"]})
    apply(reviewer, second + "/finalize", {"revision": claimed["revision"]})
    check_rate(p, b, len(ids)-1, len(ids))
    apply(admin, move_path(b), confirm(batch_for(p, b)))
    assert not batch_ids(p)
    apply(admin, restore_path(b), bin_for(admin)["items"][0])
    check_rate(p, b, len(ids)-1, len(ids))
    apply(admin, move_path(b), confirm(batch_for(p, b)))
    apply(admin, "/plan-bin/empty", empty_request(bin_for(admin)))
    with SessionLocal() as db:
        assert not db.scalar(select(Version).where(Version.batch_id == b["id"]))
        assert not db.scalar(select(Audit).where(Audit.batch_id == b["id"]))
        assert not db.scalar(select(NotificationEvent).where(NotificationEvent.payload["batch_id"].as_string() == b["id"]))
        assert not db.get(ReviewVisit, "visit") and not db.get(WorkflowMail, "test")
    assert batch_ids(s)


def test_private_scope_is_per_person_even_in_same_warehouse_and_void_is_admin_only(clients):
    p, _, admin, _ = clients
    b, _ = current(p)
    with TestClient(app) as colleague:
        sign_in(colleague, "europe_planner")
        other = apply(colleague, "/batches", {"warehouse": b["warehouse"], "period": "2026-11", "title": "另一份计划"})
        assert post(colleague, move_path(b), confirm(b)).status_code == 403
        apply(p, move_path(b), confirm(b))
        apply(colleague, move_path(other), confirm(other))
        assert [entry["id"] for entry in bin_for(colleague)["items"]] == [other["id"]]
        apply(colleague, "/plan-bin/empty", empty_request(bin_for(colleague)))
        assert [entry["id"] for entry in bin_for(p)["items"]] == [b["id"]]
        apply(p, restore_path(b), bin_for(p)["items"][0])
    apply(p, "/batches/" + b["id"] + "/void", {"revision": batch_for(p, b)["revision"]})
    closed = batch_for(p, b)
    assert not closed["can_delete"] and post(p, move_path(b), confirm(closed)).status_code == 403
    assert b["id"] not in batch_ids(admin)
    apply(admin, move_path(b), confirm(closed))
    assert apply(admin, restore_path(b), bin_for(admin)["items"][0])["state"] == "VOID"


def test_parallel_restore_and_clear_never_both_succeed(clients):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    p, _, admin, _ = clients
    b, _ = current(p)
    with SessionLocal.begin() as db:
        db.scalar(select(User).where(User.username == "europe_planner")).roles = ["ADMIN"]
    with TestClient(app) as colleague:
        sign_in(colleague, "europe_planner")
        apply(admin, move_path(b), confirm(b))
        data = bin_for(colleague)
        barrier = Barrier(2)
        def send(client, path, payload):
            barrier.wait(timeout=10)
            return post(client, path, payload).status_code
        with ThreadPoolExecutor(2) as pool:
            clear = pool.submit(send, admin, "/plan-bin/empty", empty_request(data))
            recover = pool.submit(send, colleague, restore_path(b), data["items"][0])
            assert (clear.result(), recover.result()) in ((409, 200), (200, 404))
        assert not bin_for(admin)["items"]
        assert (b["id"] in batch_ids(p)) == (recover.result() == 200)
