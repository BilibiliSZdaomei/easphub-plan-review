"""Independent sessions must invalidate the same plan, including open cross-warehouse indexes."""
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.api import app
from backend.db import SessionLocal, User
from test_api import P, clients, current, post, ready
from test_history_scope import sign_in
from test_plan_bin import apply, batch_for, bin_for, confirm, move_path, restore_path


def visible(client, *ids, management=False):
    data = apply(client, "/plan-visibility", dict(ids=list(ids), management=management))
    assert set(data) == {"visible_ids"}
    assert len(set(data["visible_ids"])) == len(data["visible_ids"])
    return set(data["visible_ids"])


def test_draft_removed_for_everyone_including_another_admin_index(clients):
    planner, reviewer, admin, other = clients
    draft, _ = current(planner)
    different, _ = current(other)
    bid, other_id = draft["id"], different["id"]
    assert visible(planner, bid, other_id, bid, "missing") == {bid}
    assert visible(reviewer, bid) == set()
    for client in (planner, reviewer):
        assert post(client, "/plan-visibility", {"ids": [bid], "management": True}).status_code == 403
    for ids in ([], [bid] * 101):
        assert post(admin, "/plan-visibility", {"ids": ids}).status_code == 422
    with SessionLocal.begin() as db:
        manager = db.scalar(select(User).where(User.username == "europe_planner"))
        manager.roles, manager.warehouses = ["ADMIN"], ["ES_NSC"]
    with TestClient(app) as colleague:
        sign_in(colleague, "europe_planner")
        assert visible(colleague, bid) == set()
        assert visible(colleague, bid, other_id, management=True) == {bid, other_id}
        apply(planner, move_path(draft), confirm(draft))
        for actor in (planner, admin, colleague, reviewer):
            assert not visible(actor, bid, "missing")
        for actor in (admin, colleague):
            assert visible(actor, bid, other_id, management=True) == {other_id}
            assert bid not in {row["id"] for row in actor.get(P + "/plan-management").json()}
            assert not bin_for(actor)["items"]
        apply(planner, restore_path(draft), bin_for(planner)["items"][0])
        assert visible(planner, bid) == {bid}
        assert visible(colleague, bid, management=True) == {bid}
        assert not visible(colleague, bid)


def test_submitted_plan_disappears_from_open_work_and_direct_links(clients):
    planner, reviewer, admin, other = clients
    plan, version = ready(planner)
    bid = plan["id"]
    path = "/versions/" + version["id"]
    sent = apply(planner, path + "/submit", {"revision": version["revision"]})
    actors = (planner, reviewer, admin)
    for actor in actors:
        assert visible(actor, bid) == {bid}
        assert actor.get(P + path + "/review-head").status_code == 200
    assert not visible(other, bid)
    apply(admin, move_path(plan), confirm(batch_for(admin, plan)))
    for actor in actors:
        assert not visible(actor, bid)
        for view in ("home", "plans", "history"):
            result = actor.get(P + "/batch-page", params={"view": view, "search": plan["number"]})
            assert result.status_code == 200 and result.json()["rows"] == []
        assert actor.get(P + path + "/review-head").status_code in (403, 404)
        assert actor.get(P + "/batches/" + bid).status_code == 404
        assert post(actor, "/exports", {"version_id": version["id"]}).status_code == 404
        assert all(n["batch_id"] != bid for n in actor.get(P + "/notification-inbox").json()["items"])
    assert post(reviewer, path + "/claim", {"revision": sent["revision"]}).status_code == 404
    assert not visible(admin, bid, management=True)
    assert not bin_for(planner)["items"]
    entry, = bin_for(admin)["items"]
    assert apply(admin, restore_path(plan), entry)["state"] == "SUBMITTED"
    for actor in actors:
        assert visible(actor, bid) == {bid}
        assert actor.get(P + path + "/review-head").json()["revision"] > sent["revision"]
