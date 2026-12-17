from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser

from backend.db import Batch, SessionLocal, User, Version
from backend.mail_delivery import mark_sending, reserve_one, settle
from backend.review_reminders import IDLE, MANUAL, UNCLAIMED, scan_due
from backend.workflow_smtp import send_workflow_mail
from test_api import P, clients, post, ready
from test_workflow_outbox import apply, deliveries
from test_workflow_smtp import smtp


def setup_review(clients, *, second=False):
    planner, reviewer, admin, _ = clients
    batch, version = ready(planner)
    uid = reviewer.get(P + "/me").json()["user"]["id"]
    with SessionLocal.begin() as db:
        db.get(User, uid).email = "review@example.invalid"
        if second:
            db.add(User(id="extra", name="Extra", active=True, username="extra", password_hash="-",
                        email="extra@example.invalid", roles=["REVIEWER"], warehouses=["UK_MAIN"]))
    path = "/versions/" + version["id"]
    sent = apply(planner, path + "/submit", {"revision": version["revision"]})
    return batch, path, sent["revision"], uid


def send_next(kind):
    message = reserve_one()
    assert message and message["kind"] == kind, message
    result, code = send_workflow_mail(message, before_data=lambda: mark_sending(message))
    assert settle(message, result, code) == "SENT"


def test_manual_once_per_round_owner_only_and_mail_delivery(clients, smtp):
    planner, reviewer, admin, other = clients
    b, path, rev, uid = setup_review(clients)
    url = path + "/nudge"
    for stranger in (reviewer, admin, other):
        assert post(stranger, url, {"revision": rev}).status_code == 403
    assert post(planner, url, {"revision": rev - 1}).status_code == 409
    first = apply(planner, url, {"revision": rev}, "once")
    assert first["queued"] == 1 and not first["duplicate"]
    assert first == apply(planner, url, {"revision": rev}, "once")
    assert apply(planner, url, {"revision": rev})["duplicate"]
    assert set(deliveries(MANUAL)) == {uid}
    assert planner.get(P + "/batches/" + b["id"]).json()["review_nudge"]["at"] == first["at"]
    send_next("SUBMITTED")
    send_next(MANUAL)
    msg = BytesParser(policy=policy.default).parsebytes(smtp.messages[-1])
    assert "计划员催单" in msg["Subject"] and "领取" in msg.get_body(preferencelist=("plain",)).get_content()
    claim = apply(reviewer, path + "/claim", {"revision": rev})
    assert apply(planner, url, {"revision": claim["revision"]})["duplicate"]
    back = apply(reviewer, path + "/return", {"revision": claim["revision"], "reason": "再核对一次"})
    assert post(planner, url, {"revision": claim["revision"]}).status_code == 409
    next_path = "/versions/" + back["version_id"]
    nv = planner.get(P + next_path).json()
    assert post(planner, next_path + "/nudge", {"revision": nv["revision"]}).status_code == 409
    resubmitted = apply(planner, next_path + "/submit", {"revision": nv["revision"]})
    assert not apply(planner, next_path + "/nudge", {"revision": resubmitted["revision"]})["duplicate"]


def test_unclaimed_all_eligible_then_idle_only_holder_and_resets(clients, smtp, monkeypatch):
    planner, reviewer, _, _ = clients
    monkeypatch.setenv("PLAN_REVIEW_SUPERVISOR_ACCOUNT", reviewer.get(P + "/me").json()["user"]["id"])
    b, path, rev, uid = setup_review(clients, second=True)
    assert set(deliveries("SUBMITTED")) == {uid}
    assert apply(planner, path + "/nudge", {"revision": rev})["recipients"] == 1
    with SessionLocal() as db:
        at = datetime.fromisoformat(db.get(Version, b["current_id"]).submitted_at)
    assert scan_due(at + timedelta(hours=24, seconds=-1)) == 0
    assert scan_due(at + timedelta(hours=24)) == 1
    assert scan_due(at + timedelta(days=5)) == 0
    assert set(deliveries(UNCLAIMED)) == {uid, "extra"}
    # The relay was offline until the timeout. Each recipient needs only the new request.
    assert deliveries("SUBMITTED")[uid].last_error == "NEWER_REMINDER"
    assert deliveries(MANUAL)[uid].last_error == "NEWER_REMINDER"
    send_next(UNCLAIMED)
    send_next(UNCLAIMED)
    assert reserve_one() is None
    assert len(smtp.messages) == 2
    claimed = apply(reviewer, path + "/claim", {"revision": rev})
    with SessionLocal() as db:
        claimed_at = datetime.fromisoformat(db.get(Batch, b["id"]).updated_at)
    assert scan_due(claimed_at + timedelta(hours=48, seconds=-1)) == 0
    assert scan_due(claimed_at + timedelta(hours=48)) == 1
    assert set(deliveries(IDLE)) == {uid}
    send_next(IDLE)
    assert scan_due(claimed_at + timedelta(days=8)) == 0
    row = reviewer.get(P + path).json()["items"][0]
    changed = apply(reviewer, path + "/reviews", {"revision": claimed["revision"], "ids": [row["id"]],
                                                 "decision": "APPROVED"})
    with SessionLocal() as db:
        last = datetime.fromisoformat(db.get(Batch, b["id"]).updated_at)
    assert scan_due(last + timedelta(hours=47)) == 0
    assert scan_due(last + timedelta(hours=48)) == 1
    assert deliveries(IDLE)[uid].payload["reviewed_count"] == 1
    apply(reviewer, path + "/transfer", {"revision": changed["revision"], "reviewer_id": "extra"})
    assert scan_due(datetime.now(timezone.utc) + timedelta(hours=49)) == 1
    assert set(deliveries(IDLE)) == {uid, "extra"}


def test_stale_mail_cancelled_at_both_transport_boundaries(clients, smtp):
    planner, reviewer, _, _ = clients
    b, path, rev, uid = setup_review(clients)
    send_next("SUBMITTED")
    apply(planner, path + "/nudge", {"revision": rev})
    message = reserve_one()
    assert message["kind"] == MANUAL
    assert scan_due(datetime.now(timezone.utc) + timedelta(hours=25)) == 1
    claimed = apply(reviewer, path + "/claim", {"revision": rev})
    assert not mark_sending(message)
    assert reserve_one() is None
    for kind in (MANUAL, UNCLAIMED):
        assert deliveries(kind)[uid].state == "CANCELLED"
    assert scan_due(datetime.now(timezone.utc) + timedelta(days=3)) == 1
    apply(reviewer, path + "/finalize", {"revision": claimed["revision"], "outcome": "APPROVED"})
    assert reserve_one() is None
    assert deliveries(IDLE)[uid].state == "CANCELLED"
    assert scan_due(datetime.now(timezone.utc) + timedelta(days=10)) == 0


def test_no_smtp_truthful_inbox_only_and_no_clock_reset(clients, monkeypatch):
    monkeypatch.delenv("PLAN_REVIEW_SMTP_HOST", raising=False)
    planner, reviewer, _, _ = clients
    b, path, rev, uid = setup_review(clients)
    claimed = apply(reviewer, path + "/claim", {"revision": rev})
    before = planner.get(P + "/batches/" + b["id"]).json()
    result = apply(planner, path + "/nudge", {"revision": claimed["revision"]})
    assert not result["smtp"] and not result["queued"]
    assert not deliveries(MANUAL)
    after = planner.get(P + "/batches/" + b["id"]).json()
    assert after["updated_at"] == before["updated_at"] and after["revision"] == before["revision"]
    from backend.jobs import deliver_notifications
    from backend.notification_inbox import inbox
    while deliver_notifications():
        pass
    with SessionLocal() as db:
        items = inbox(db, db.get(User, uid), kind="REMINDER")["items"]
        assert len(items) == 1 and items[0]["action"] == "REVIEW"


def test_competing_tabs_and_two_timeout_scanners_share_one_event(clients, smtp):
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy import func, select
    from backend.db import NotificationEvent, WorkflowMail

    planner, reviewer, _, _ = clients
    b, path, rev, uid = setup_review(clients)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: apply(planner, path + "/nudge", {"revision": rev}), range(2)))
        assert sorted(r["duplicate"] for r in results) == [False, True]
        assert results[0]["at"] == results[1]["at"]
        later = datetime.now(timezone.utc) + timedelta(hours=24)
        assert sum(pool.map(lambda _: scan_due(later), range(2))) == 1
    with SessionLocal() as db:
        for kind in (MANUAL, UNCLAIMED):
            assert db.scalar(select(func.count()).select_from(WorkflowMail).where(WorkflowMail.kind == kind)) == 1
        events = db.scalars(select(NotificationEvent)).all()
        assert sum(e.payload.get("kind") == "REMINDER" for e in events) == 2
    row = next(r for r in planner.get(P + "/batches").json() if r["id"] == b["id"])
    assert row["review_nudge"]["at"] == results[0]["at"]
    assert "review_nudge" not in next(r for r in reviewer.get(P + "/batches").json() if r["id"] == b["id"])


def test_reviewer_loses_access_and_nudge_goes_to_available_warehouse_pool(clients, smtp):
    planner, reviewer, _, _ = clients
    b, path, rev, uid = setup_review(clients, second=True)
    claimed = apply(reviewer, path + "/claim", {"revision": rev})
    with SessionLocal.begin() as db:
        db.get(User, uid).active = False
    assert scan_due(datetime.now(timezone.utc) + timedelta(hours=49)) == 0
    result = apply(planner, path + "/nudge", {"revision": claimed["revision"]})
    assert result["queued"] == 1 and set(deliveries(MANUAL)) == {"extra"}
    from backend.review_reminders import still_needed
    with SessionLocal() as db:
        assert still_needed(db, deliveries(MANUAL)["extra"])


def test_idle_at_hundred_percent_needs_final_review_and_no_followup_after_return(clients, smtp):
    planner, reviewer, _, _ = clients
    b, path, rev, uid = setup_review(clients)
    claimed = apply(reviewer, path + "/claim", {"revision": rev})
    ids = [r["id"] for r in reviewer.get(P + path).json()["items"]]
    checked = apply(reviewer, path + "/reviews", {"revision": claimed["revision"],
                                              "decision": "APPROVED", "ids": ids})
    assert scan_due(datetime.now(timezone.utc) + timedelta(hours=49)) == 1
    assert deliveries("SUBMITTED")[uid].last_error == "REVIEW_MOVED"
    send_next(IDLE)
    assert len(smtp.messages) == 1
    msg = BytesParser(policy=policy.default).parsebytes(smtp.messages[-1])
    assert "请确认终审结果" in msg.get_body(preferencelist=("plain",)).get_content()
    apply(reviewer, path + "/return", {"revision": checked["revision"]})
    assert scan_due(datetime.now(timezone.utc) + timedelta(days=7)) == 0
