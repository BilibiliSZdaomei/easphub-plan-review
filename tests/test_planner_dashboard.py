from copy import deepcopy

from backend.db import SessionLocal, Version
from test_api import P, clients, post, ready
from test_work_records import report
from test_workflow_outbox import apply


def test_new_and_copied_plan_use_current_planner_and_market(clients):
    planner = clients[0]
    owner = planner.get(P + "/me").json()["user"]["name"]
    spec = {"warehouse": "UK_MAIN", "period": "2026-W50", "replenishment_type": "AB类补货",
            "plan_date": "2026-12-15", "title": "忽略客户端伪造的市场和姓名"}
    batch = apply(planner, "/batches", spec)
    assert batch["title"] == f"AB类补货-20261215-英国-{owner}"
    assert planner.get(P + "/batches/" + batch["id"]).json()["market_name"] == "英国"
    updated = apply(planner, "/batches/" + batch["id"] + "/copy",
                    dict(spec, replenishment_type="  活动补货  ", period="2027-01"))
    assert updated["title"] == f"活动补货-20261215-英国-{owner}"
    for fields in ({"replenishment_type": "  "}, {"plan_date": "2026-02-29"},
                   {"replenishment_type": "a" * 120}, {"replenishment_type": "aa\nbb"}):
        assert post(planner, "/batches", {**spec, **fields}).status_code in (400, 422)


def batch_for(planner, batch):
    return next(row for row in planner.get(P + "/batches").json() if row["id"] == batch["id"])


def check_rate(planner, batch, released, known):
    for _ in range(2):
        assert batch_for(planner, batch)["first_release"] == {"released": released, "known": known}
    totals = next(p for p in report(planner)["first_round"]["plans"] if p["batch"] == batch["id"])
    assert (totals["released"], totals["released"] + totals["not_released"]) == (released, known)


def test_queue_follows_progress_then_first_releases_after_split(clients, monkeypatch):
    planner, reviewer, _, _ = clients
    b, draft = ready(planner)
    path = "/versions/" + draft["id"]
    ids = [row["id"] for row in draft["items"]]
    submission = apply(planner, path + "/submit", {"revision": draft["revision"]})
    assert batch_for(planner, b)["summary"]["reviewed"] == 0
    claim = apply(reviewer, path + "/claim", {"revision": submission["revision"]})
    progress = apply(reviewer, path + "/reviews", {"revision": claim["revision"], "ids": ids[:-1],
                                                "decision": "APPROVED"})
    current = batch_for(planner, b)
    assert current["summary"]["reviewed"] == len(ids) - 1 and "first_release" not in current
    reviewed = apply(reviewer, path + "/reviews", {"revision": progress["revision"], "ids": ids[-1:],
                                                "decision": "REJECTED"})
    pending = batch_for(planner, b)
    assert pending["summary"]["reviewed"] == len(ids) and "first_release" not in pending
    back = apply(reviewer, path + "/return", {"revision": reviewed["revision"], "mode": "release_approved"})
    revised = "/versions/" + back["version_id"]
    with monkeypatch.context() as patch:
        # A returned V2 should only need the frozen V1 counts, not the full plan rows.
        patch.setattr("backend.first_release._tally", lambda *_: 1 / 0)
        check_rate(planner, b, len(ids) - 1, len(ids))
        assert batch_for(reviewer, b)["first_release"] == {"released": len(ids) - 1, "known": len(ids)}
        submitted = apply(planner, revised + "/submit", {"revision": planner.get(P + revised).json()["revision"]})
        check_rate(planner, b, len(ids) - 1, len(ids))
        claimed = apply(reviewer, revised + "/claim", {"revision": submitted["revision"]})
        current = batch_for(planner, b)
        assert current["summary"]["total"] == 1 and current["summary"]["reviewed"] == 0
        assert current["review_nudge"]["at"] is None
        check_rate(planner, b, len(ids) - 1, len(ids))
    apply(reviewer, revised + "/finalize", {"revision": claimed["revision"]})
    check_rate(planner, b, len(ids) - 1, len(ids))


def test_return_then_new_material_is_first_in_its_own_round(clients):
    planner, reviewer, _, _ = clients
    b, draft = ready(planner)
    path = "/versions/" + draft["id"]
    sent = apply(planner, path + "/submit", {"revision": draft["revision"]})
    claimed = apply(reviewer, path + "/claim", {"revision": sent["revision"]})
    back = apply(reviewer, path + "/return", {"revision": claimed["revision"]})
    check_rate(planner, b, 0, len(draft["items"]))
    vid = back["version_id"]
    path = "/versions/" + vid
    with SessionLocal.begin() as db:
        revised = db.get(Version, vid)
        items = deepcopy(revised.items)
        new = deepcopy(items[0])
        new["id"] = "added"
        new["input"]["material_code"] = "NEW-PART"
        items[0]["id"] = "reimported"
        revised.items = [*items, new]
    sent = apply(planner, path + "/submit", {"revision": planner.get(P + path).json()["revision"]})
    check_rate(planner, b, 0, len(draft["items"]))
    claimed = apply(reviewer, path + "/claim", {"revision": sent["revision"]})
    apply(reviewer, path + "/finalize", {"revision": claimed["revision"]})
    check_rate(planner, b, 1, len(draft["items"]) + 1)


def test_queue_keeps_first_outcome_after_multiple_returns(clients):
    planner, reviewer, _, _ = clients
    b, draft = ready(planner)
    assert "first_release" not in batch_for(planner, b)
    path = "/versions/" + draft["id"]
    total = len(draft["items"])
    for i in range(2):
        state = planner.get(P + path).json()
        sent = apply(planner, path + "/submit", {"revision": state["revision"]})
        claimed = apply(reviewer, path + "/claim", {"revision": sent["revision"]})
        ids = [row["id"] for row in state["items"]]
        one = apply(reviewer, path + "/reviews", {"revision": claimed["revision"],
                    "ids": ids[:1], "decision": "APPROVED"})
        rest = apply(reviewer, path + "/reviews", {"revision": one["revision"],
                     "ids": ids[1:], "decision": "REJECTED"})
        back = apply(reviewer, path + "/return", {"revision": rest["revision"], "mode": "release_approved"})
        path = "/versions/" + back["version_id"]
        check_rate(planner, b, 1, total)
        assert batch_for(planner, b)["summary"]["total"] == total - i - 1


def test_declining_entire_plan_releases_no_lines(clients):
    planner, reviewer, _, _ = clients
    b, draft = ready(planner)
    path = "/versions/" + draft["id"]
    sent = apply(planner, path + "/submit", {"revision": draft["revision"]})
    claimed = apply(reviewer, path + "/claim", {"revision": sent["revision"]})
    one = apply(reviewer, path + "/reviews", {"revision": claimed["revision"],
                                         "ids": [draft["items"][0]["id"]], "decision": "REJECTED"})
    apply(reviewer, path + "/finalize", {"revision": one["revision"], "outcome": "REJECTED", "reason": "取消"})
    check_rate(planner, b, 0, len(draft["items"]))


def test_one_round_approval_includes_exceptions_without_loading_history(clients, monkeypatch):
    planner, reviewer, _, _ = clients
    b, draft = ready(planner)
    path = "/versions/" + draft["id"]
    sent = apply(planner, path + "/submit", {"revision": draft["revision"]})
    claimed = apply(reviewer, path + "/claim", {"revision": sent["revision"]})
    apply(reviewer, path + "/finalize", {"revision": claimed["revision"]})
    monkeypatch.setattr("backend.first_release._tally", lambda *_: 1 / 0)
    check_rate(planner, b, len(draft["items"]), len(draft["items"]))
    assert report(planner)["first_round"]["total"]["exceptions"] > 0
