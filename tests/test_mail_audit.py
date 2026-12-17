"""Workflow mail acceptance on a disposable database and a loopback-only SMTP sink."""
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser

import pytest
from sqlalchemy import select

from backend.db import SessionLocal, User, WorkflowMail
from backend.mail_delivery import mark_sending, plan_link, reserve_one, settle
from backend.mail_overview import progress_label, release_totals
from backend.review_reminders import MANUAL, UNCLAIMED, scan_due
from backend.workflow_mail_templates import EVENT_COPY, render_payload
from backend.workflow_outbox import _returned_preview
from backend.workflow_smtp import send_workflow_mail
from test_api import P, clients
from test_review_reminders import setup_review, send_next
from test_workflow_mail_templates import PAYLOAD
from test_workflow_outbox import apply, deliveries
from test_workflow_smtp import smtp

PUBLIC = "https://plans.example.invalid/plan-review"


def account(client, email):
    uid = client.get(P + "/me").json()["user"]["id"]
    with SessionLocal.begin() as db:
        db.get(User, uid).email = email
    return uid


def test_reclaim_and_handoff_invalidate_backlogged_tasks(clients, smtp):
    planner, reviewer, admin, _ = clients
    _, path, rev, rid = setup_review(clients)
    aid = account(admin, "next@example.invalid")
    waiting = reserve_one()
    assert waiting["kind"] == "SUBMITTED"
    claim = apply(reviewer, path + "/claim", {"revision": rev})
    assert not mark_sending(waiting)
    assert deliveries("SUBMITTED")[rid].state == "CANCELLED"
    first = apply(reviewer, path + "/transfer", {"revision": claim["revision"], "reviewer_id": aid})
    old = reserve_one()
    assert old["kind"] == "TRANSFERRED"
    second = apply(admin, path + "/transfer", {"revision": first["revision"], "reviewer_id": rid})
    assert not mark_sending(old)
    assert deliveries("TRANSFERRED")[aid].state == "CANCELLED"
    apply(reviewer, path + "/transfer", {"revision": second["revision"], "reviewer_id": aid})
    send_next("TRANSFERRED")
    assert len(smtp.messages) == 1 and reserve_one() is None
    assert b"next@example.invalid" in smtp.messages[0]


def test_old_retry_cannot_send_after_claim_even_without_transition_cleanup(clients, smtp):
    _, reviewer, _, _ = clients
    _, path, rev, uid = setup_review(clients)
    job = reserve_one()
    assert settle(job, "retry", "SMTP_TEMPORARY") == "RETRY"
    apply(reviewer, path + "/claim", {"revision": rev})
    with SessionLocal.begin() as db:
        mail = db.get(WorkflowMail, job["id"])
        # Simulate the queue left by an earlier release.
        mail.state, mail.next_attempt_at, mail.last_error = "RETRY", 0, "SMTP_TEMPORARY"
    assert reserve_one() is None
    assert deliveries("SUBMITTED")[uid].last_error == "REVIEW_MOVED"
    assert not smtp.messages


def test_claimed_confirmation_drops_after_reassignment(clients, smtp):
    _, reviewer, admin, _ = clients
    _, path, rev, _ = setup_review(clients, second=True)
    aid = account(admin, "lead@example.invalid")
    claim = apply(reviewer, path + "/claim", {"revision": rev})
    assert deliveries("CLAIMED")["extra"].state == "QUEUED"
    apply(reviewer, path + "/transfer", {"revision": claim["revision"], "reviewer_id": aid})
    assert deliveries("CLAIMED")["extra"].state == "CANCELLED"
    send_next("TRANSFERRED")
    assert reserve_one() is None


def test_manual_reminder_preserves_other_reviewers_timeout(clients, smtp, monkeypatch):
    planner, reviewer, _, _ = clients
    uid = reviewer.get(P + "/me").json()["user"]["id"]
    monkeypatch.setenv("PLAN_REVIEW_SUPERVISOR_ACCOUNT", uid)
    _, path, rev, _ = setup_review(clients, second=True)
    assert scan_due(datetime.now(timezone.utc) + timedelta(hours=25)) == 1
    apply(planner, path + "/nudge", {"revision": rev})
    assert deliveries(UNCLAIMED)[uid].state == "CANCELLED"
    assert deliveries(UNCLAIMED)["extra"].state == "QUEUED"
    assert deliveries(MANUAL)[uid].state == "QUEUED"
    for _ in range(2):
        message = reserve_one()
        assert mark_sending(message) and settle(message, "sent") == "SENT"
    assert reserve_one() is None


def test_revise_during_smtp_preserves_release_without_stale_task(clients, smtp, monkeypatch):
    planner, reviewer, *_ = clients
    monkeypatch.setenv("PLAN_REVIEW_PUBLIC_URL", PUBLIC)
    owner = account(planner, "owner@example.invalid")
    _, path, rev, _ = setup_review(clients)
    rev = apply(reviewer, path + "/claim", {"revision": rev})["revision"]
    lines = reviewer.get(P + path).json()["items"]
    for rows, decision in [(lines[:-1], "APPROVED"), (lines[-1:], "REJECTED")]:
        rev = apply(reviewer, path + "/reviews", {
            "ids": [r["id"] for r in rows], "revision": rev, "decision": decision,
            "reason_code": "补货节奏" if decision == "REJECTED" else "",
        })["revision"]
    split = apply(reviewer, path + "/return", {"revision": rev, "mode": "release_approved"})
    snap = deliveries("RELEASE_RETURN")[owner].payload
    assert snap["release_quantities"]["rows"] == len(lines) - 1
    original = reserve_one()
    assert "修改退回行" in original["text"] and "配合船期或到货时间" in original["text"]
    draft = "/versions/" + split["version_id"]
    doc = planner.get(P + draft).json()
    item = doc["items"][0]
    new_qty = str(int(float(item["input"].get("sea_plan_qty") or 0)) + 7)
    changed = planner.patch(P + draft + "/items", json={"revision": doc["revision"], "changes": [
        {"id": item["id"], "values": {"sea_plan_qty": new_qty, "reason": "核实需求"}}
    ]})
    assert changed.status_code == 200
    apply(planner, draft + "/submit", {"revision": changed.json()["revision"]})
    assert send_workflow_mail(original, lambda: mark_sending(original)) == ("retry", "DELIVERY_SUPERSEDED")
    assert settle(original, "retry") is None
    assert not smtp.messages
    send_next("RELEASE_RETURN")
    send_next("RESUBMITTED")
    first, second = [BytesParser(policy=policy.default).parsebytes(raw) for raw in smtp.messages]
    for part in first.iter_parts():
        body = part.get_content()
        assert "已重新提交" in body and "修改退回行" not in body
        assert "section=released" in body and path.split("/")[-1] in body and "section=returned" not in body
    for part in second.iter_parts():
        assert "数量调整 1 行" in part.get_content()
    assert "V2" in second["Subject"]
    assert reserve_one() is None


def test_diagnostics_scoped_and_never_expose_addresses_or_transport_errors(clients, smtp, monkeypatch):
    planner, _, admin, _ = clients
    _, _, _, reviewer_id = setup_review(clients, second=True)
    monkeypatch.setenv("PLAN_REVIEW_SMTP_PORT", "99999")
    monkeypatch.setenv("PLAN_REVIEW_PUBLIC_URL", "https://example.invalid:bad/plan-review")
    with SessionLocal.begin() as db:
        waiting = db.scalar(select(WorkflowMail).where(WorkflowMail.recipient_id == reviewer_id))
        waiting.state, waiting.destination = "WAITING_EMAIL", None
        problem = db.scalar(select(WorkflowMail).where(WorkflowMail.recipient_id == "extra"))
        problem.state, problem.last_error = "FAILED", "do-not-export-this"
    path = P + "/mail-delivery/status?details=true"
    assert planner.get(path).status_code == 403
    response = admin.get(path)
    assert response.status_code == 200
    info = response.json()["details"]
    assert not info["configuration_valid"] and not info["plan_link_available"]
    assert info["missing"][0]["count"] == 1 and info["issues"][0]["code"] == "OTHER"
    assert "example.invalid" not in response.text and "do-not-export-this" not in response.text
    with SessionLocal.begin() as db:
        db.get(WorkflowMail, problem.id).warehouse = "OUT_OF_SCOPE"
    assert not admin.get(path).json()["details"]["issues"]


def test_no_misleading_quantities_or_approval_notes():
    assert not release_totals({"rows": 1, "invalid": 1, "sea": {"pcs": "7"}, "air": {"pcs": None}}, 1)
    assert not release_totals({"rows": 1, "sea": {"kg": "7"}, "air": {"pcs": "1"}}, 1)
    totals = release_totals({"rows": 2, "sea": {"kg": "3", "pcs": "8"}, "air": {"kg": "0", "pcs": "2"}}, 2)
    assert totals[0][1] == "3 kg · 8 pcs" and totals[1][1] == "0 kg · 2 pcs"
    assert progress_label(4515, 1, 4516) == "99.9%"
    assert progress_label(4516, 0, 4516) == "100%"
    assert not progress_label(16, 8, 15)
    final = render_payload(dict(PAYLOAD, kind="IDLE_48H", reviewed_count=12, pending_count=0, declined_count=1), None)
    for part in ("text", "html"):
        assert "48 hours" in final[part] and "1 declined line before" in final[part]
    revision = render_payload(dict(PAYLOAD, kind="RESUBMITTED", changes={"quantity": 1, "note": 2}), None)
    assert "1 line with revised quantities, 2 lines with changes to notes only" in revision["text"]
    preview, = _returned_preview([{"input": {"material_code": "A"}, "result": {},
                                   "previous_decision": {"status": "APPROVED", "reason_code": "补货节奏"},
                                   "return_requested": True}])
    assert preview["reason"] == ""


@pytest.mark.parametrize("kind", EVENT_COPY)
def test_inbox_subject_and_bilingual_bodies(kind, monkeypatch):
    monkeypatch.setenv("PLAN_REVIEW_PUBLIC_URL", PUBLIC)
    link = plan_link("a"*32)
    payload = dict(PAYLOAD, kind=kind, reviewed_count=9, pending_count=3, attention_count=2,
                   version_id="b"*32, reviewed_version_no=2, reviewed_version_id="b"*32, state="IN_REVIEW")
    msg = render_payload(payload, link)
    assert "V2" in msg["subject"] and "UK" in msg["subject"]
    for part in ("text", "html"):
        body = msg[part]
        assert link in body and "EX-14" in body
        if kind in ("TRANSFERRED", "IDLE_48H", "REVIEW_NUDGE", "RESUBMITTED"):
            assert "75%" in body and "Progress" in body
