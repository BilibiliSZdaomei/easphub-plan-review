"""Review administrators retain admin grants and opt into warehouse review notifications."""
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.api import app
from backend.audit_identity import actor_label, role_at_write
from backend.db import Audit, SessionLocal, User, Version
from backend.demo import DEMO_PASSWORD
from backend.mail_delivery import reserve_one, still_authorized
from backend.review_reminders import MANUAL, UNCLAIMED, scan_due
from backend.roles import has_role
from test_api import P, clients, current, post
from test_review_reminders import send_next
from test_submission_recipients import assert_audience
from test_workflow_outbox import apply, deliveries
from test_workflow_smtp import smtp


def person(client):
    return client.get(P + "/me").json()["user"]


def sign_in(client, username):
    session = client.post(P + "/sessions", json={"username": username, "password": DEMO_PASSWORD})
    assert session.status_code == 200
    client.headers["X-CSRF-Token"] = session.json()["csrf"]
    return person(client)


def set_access(admin, uid, role, **extras):
    response = admin.patch(P + "/users/" + uid, json={"roles": [role], **extras})
    assert response.status_code == 200, response.text
    return response.json()


def prepare(clients):
    planner, first, admin, _ = clients
    batch, version = current(planner)
    path = "/versions/" + version["id"]
    one = person(first)["id"]
    set_access(admin, one, "ADMIN", email="first@example.invalid")
    second = apply(admin, "/users", dict(username="new-admin", name="第二位", roles=["ADMIN"],
                   warehouses=["UK_MAIN"], password=DEMO_PASSWORD, email="second@example.invalid"))
    two = second["id"]
    previous = planner.get(P + path + "/confirmation").json()
    assert previous["pool_names"] == []
    for user_id in (one, two):
        set_access(admin, user_id, "REVIEW_ADMIN")
    return batch, path, one, two, previous


def test_two_review_admins_get_mail_and_admin_access(clients, smtp):
    planner, first, admin, _ = clients
    batch, path, one, two, previous = prepare(clients)
    assert first.get(P + "/users").status_code == 401
    assert sign_in(first, "test_reviewer")["roles"] == ["REVIEW_ADMIN"]
    assert first.get(P + "/users").status_code == 200
    assert first.get(P + "/admin/storage/capacity").status_code == 200
    apply(first, "/users", dict(username="added-by-review-admin", name="新增账号", roles=["PLANNER"],
                               warehouses=["UK_MAIN"], password=DEMO_PASSWORD))
    report = planner.get(P + path + "/confirmation").json()
    choices = report["submission_recipients"]
    assert choices["default"] == "all"
    assert {row["value"] for row in choices["options"]} == {one, two, "all"}
    assert sorted(report["pool_names"]) == sorted([person(first)["name"], "第二位"])
    request = dict(revision=report["revision"], recipient="all", issue_hash=report["issue_hash"])
    assert post(planner, path + "/submit", {**request, "pool_hash": previous["pool_hash"]}).status_code == 409
    submitted = apply(planner, path + "/submit", {**request, "pool_hash": report["pool_hash"]})
    assert_audience(batch, "SUBMITTED", "SUBMITTED", {one, two})
    send_next("SUBMITTED")
    send_next("SUBMITTED")
    assert reserve_one() is None
    assert sorted(smtp.recipients) == ["<first@example.invalid>", "<second@example.invalid>"]
    assert len(smtp.messages) == 2
    for raw in smtp.messages:
        mail = BytesParser(policy=policy.default).parsebytes(raw)
        assert batch["number"] in str(mail["Subject"]) or batch["number"] in mail.get_body(("plain",)).get_content()
    assert person(admin)["id"] not in deliveries("SUBMITTED")
    claimed = apply(first, path + "/claim", {"revision": submitted["revision"]})
    assert_audience(batch, "CLAIMED", "CLAIMED", {two})
    send_next("CLAIMED")
    assert smtp.recipients[-1] == "<second@example.invalid>"
    received = apply(first, path + "/transfer", dict(revision=claimed["revision"], reviewer_id=two))
    with TestClient(app) as second:
        assert sign_in(second, "new-admin")["roles"] == ["REVIEW_ADMIN"]
        assert second.get(P + "/users").status_code == 200
        returned = apply(second, path + "/return", dict(revision=received["revision"]))
        new = "/versions/" + returned["version_id"]
        report = planner.get(P + new + "/confirmation").json()
        names = report["submission_recipients"]
        assert names["default"] == two and [o["value"] for o in names["options"]].count(two) == 1
        apply(planner, new + "/submit", {"revision": report["revision"]})
        assert set(deliveries("RESUBMITTED")) == {two}


def test_named_review_admin_gets_single_notification_and_nudge(clients, smtp):
    planner = clients[0]
    batch, path, one, two, _ = prepare(clients)
    info = planner.get(P + path + "/confirmation").json()
    sent = apply(planner, path + "/submit", dict(revision=info["revision"], recipient=two))
    assert_audience(batch, "SUBMITTED", "SUBMITTED", {two})
    send_next("SUBMITTED")
    assert smtp.recipients == ["<second@example.invalid>"]
    apply(planner, path + "/nudge", dict(revision=sent["revision"]))
    assert set(deliveries(MANUAL)) == {two}
    send_next(MANUAL)
    assert smtp.recipients == ["<second@example.invalid>"] * 2
    with SessionLocal() as db:
        stamp = datetime.fromisoformat(db.get(Version, batch["current_id"]).submitted_at)
    assert scan_due(stamp + timedelta(hours=24)) == 1
    assert set(deliveries(UNCLAIMED)) == {one, two}


def test_configured_review_admin_is_not_duplicated_or_displaced(clients, monkeypatch):
    planner = clients[0]
    batch, path, one, two, _ = prepare(clients)
    monkeypatch.setenv("PLAN_REVIEW_SUPERVISOR_ACCOUNT", "test_reviewer")
    monkeypatch.setenv("PLAN_REVIEW_SECOND_REVIEWER_ACCOUNT", two)
    info = planner.get(P + path + "/confirmation").json()
    menu = info["submission_recipients"]
    assert menu["default"] == one and [o["value"] for o in menu["options"]] == [one, two, "all"]
    apply(planner, path + "/submit", dict(revision=info["revision"]))
    assert_audience(batch, "SUBMITTED", "SUBMITTED", {one})


@pytest.mark.parametrize("reason", ["disabled", "warehouse", "role", "former_owner"])
def test_removed_recipient_cannot_be_chosen_or_receive_broadcast(clients, reason):
    planner = clients[0]
    batch, path, one, two, _ = prepare(clients)
    old = planner.get(P + path + "/confirmation").json()
    with SessionLocal.begin() as db:
        person = db.get(User, two)
        if reason == "disabled":
            person.active = False
        elif reason == "warehouse":
            person.warehouses = ["ES_NSC"]
        elif reason == "role":
            person.roles = ["ADMIN"]
        else:
            db.add(Audit(user_id=one, action="移交计划", batch_id=batch["id"], detail={"from_id": two}))
    fresh = planner.get(P + path + "/confirmation").json()
    assert {r["value"] for r in fresh["submission_recipients"]["options"]} == {one, "all"}
    request = dict(revision=old["revision"])
    assert post(planner, path + "/submit", {**request, "recipient": two}).status_code == 422
    assert post(planner, path + "/submit", {**request, "recipient": "all", "pool_hash": old["pool_hash"]}).status_code == 409
    apply(planner, path + "/submit", request)
    assert_audience(batch, "SUBMITTED", "SUBMITTED", {one})


@pytest.mark.parametrize("direct", [True, False])
def test_review_role_removed_before_smtp_delivery(clients, smtp, direct):
    planner, _, admin, _ = clients
    batch, path, one, two, _ = prepare(clients)
    info = planner.get(P + path + "/confirmation").json()
    apply(planner, path + "/submit", dict(revision=info["revision"], recipient=two if direct else "all"))
    set_access(admin, two, "ADMIN")
    if not direct:
        set_access(admin, one, "ADMIN")
    for _ in range(3):
        assert reserve_one() is None
    assert not smtp.messages
    assert all(m.state == "CANCELLED" for m in deliveries("SUBMITTED").values())


def test_review_admin_self_protection_own_work_and_bulk_import(clients):
    planner, _, admin, _ = clients
    myself = person(admin)["id"]
    set_access(admin, myself, "REVIEW_ADMIN")
    assert sign_in(admin, "test_steward")["roles"] == ["REVIEW_ADMIN"]
    assert admin.patch(P + "/users/" + myself, json={"roles": ["REVIEWER"]}).status_code == 422
    assert admin.patch(P + "/users/" + myself, json={"active": False}).status_code == 422
    assert set_access(admin, myself, "REVIEW_ADMIN", email="manager@example.invalid")["email"] == "manager@example.invalid"
    table = "账号\t姓名\t初始密码\t角色\t授权仓库\n" + "\n".join(
        f"review-{i}\t管理员{i}\tsynthetic\t{role}\tUK_MAIN" for i, role in enumerate(
            ["复审管理员", "REVIEW_ADMIN", "Review administrator"]))
    rows = apply(admin, "/users/bulk/preview", {"table": table})["rows"]
    assert all(row["roles"] == ["REVIEW_ADMIN"] and not row["issues"] for row in rows)
    assert apply(admin, "/users/bulk", {"table": table})["created"] == 3
    snapshot = current(planner)[1]["snapshot"]["id"]
    batch = apply(admin, "/batches", dict(warehouse="UK_MAIN", period="2026-12", title="自己的申报",
                                         snapshot_id=snapshot, use_snapshot_plan=True))
    path = "/versions/" + batch["current_id"]
    choices = admin.get(P + path + "/confirmation").json()
    assert myself not in {row["value"] for row in choices["submission_recipients"]["options"]}
    active = apply(admin, path + "/submit", {"revision": choices["revision"]})
    assert myself not in deliveries("SUBMITTED")
    assert post(admin, path + "/claim", {"revision": active["revision"]}).status_code == 403
    set_access(admin, myself, "ADMIN")


def test_review_admin_legacy_mail_and_audit_labels():
    account = SimpleNamespace(roles=["REVIEW_ADMIN"], warehouses=["UK_MAIN"], active=True)
    old_mail = SimpleNamespace(payload={}, warehouse="UK_MAIN", kind="SUBMITTED")
    assert all(has_role(account, grant) for grant in ["ADMIN", "REVIEWER", "PLANNER", "REVIEW_ADMIN"])
    assert still_authorized(account, old_mail)
    assert role_at_write("创建导出", {}, account.roles) == "REVIEW_ADMIN"
    assert actor_label("Lin", "REVIEW_ADMIN", "en") == "Lin (Review administrator)"
    assert actor_label("Lin", "REVIEW_ADMIN") == "Lin（复审管理员）"
    account.roles = ["ADMIN"]
    assert not still_authorized(account, old_mail) and not has_role(account, "REVIEW_ADMIN")
    account.roles = ["ADMIN", "REVIEWER"]
    assert still_authorized(account, old_mail)
