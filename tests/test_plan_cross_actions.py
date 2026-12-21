"""The same plan can be renamed, moved, returned, recycled and restored across open sessions."""
from test_api import P, clients, post
from test_plan_bin import apply, bin_for, confirm, move_path, restore_path
from test_plan_market import body, checked, grant
from test_plan_rename import details, rename
from test_planner_reference import ok
from test_quantity_rounds import submit
from test_return_feedback_lineage import comparison, decide, send_back, sheets, start


def labels(actor, bid, management=False):
    return ok(post(actor, "/plan-visibility", {
        "ids": [bid, "not-a-plan"], "include_labels": True, "management": management,
    }))


def test_feedback_and_open_headers_survive_country_rename_and_recycling(clients):
    planner, reviewer, admin, other = clients
    plan, first, ids = start(planner, reviewer)
    bid = plan["id"]
    url = "/batches/" + bid
    grant(planner, "UK_MAIN", "ES_NSC")
    grant(reviewer, "UK_MAIN", "ES_NSC")
    original_title = details(planner, plan)["title"]
    assert original_title
    assert labels(other, bid) == {"visible_ids": [], "labels": {}}
    assert post(other, "/plan-visibility", {"ids": [bid], "include_labels": True, "management": True}).status_code == 403
    decide(reviewer, first, [ids["TEST-2"]], reason="核对在途后减少补货量")
    decide(reviewer, first, [v for k, v in ids.items() if k != "TEST-2"], "APPROVED")
    second = send_back(reviewer, first, True)
    submit(planner, reviewer, second)
    initial = details(planner, plan)
    title = "第 51 周 · 更正后"
    ok(rename(admin, initial, title))
    head = ok(reviewer.get(P + second + "/review-head"))
    assert head["batch_title"] == title and head["revision"] == initial["revision"]
    assert labels(planner, bid)["labels"] == {bid: {"title": title, "warehouse": initial["warehouse"]}}
    before = details(admin, plan)
    preview, data = checked(admin, url, body(before))
    assert preview["released"] == 4
    moved = ok(post(admin, url + "/country", data))
    assert moved["warehouse"] == "ES_NSC"
    assert post(admin, move_path(plan), confirm(before)).status_code == 409
    for path in (first, second):
        head = ok(reviewer.get(P + path + "/review-head"))
        assert head["batch_title"] == title and head["batch_warehouse"] == "ES_NSC"
    third = send_back(reviewer, second)
    current = details(planner, plan)
    assert current["title"] == title and current["warehouse"] == "ES_NSC"
    assert labels(admin, bid, True)["labels"] == {bid: {"title": title, "warehouse": "ES_NSC"}}
    assert not current["can_change_country"] and current["can_rename"]
    apply(admin, move_path(plan), confirm(current))
    for actor in (admin, planner, reviewer):
        assert labels(actor, bid) == {"visible_ids": [], "labels": {}}
        assert actor.get(P + first + "/review-head").status_code == 403
        assert actor.get(P + third + "/review-head").status_code == 403
    assert labels(admin, bid, True)["labels"] == {}
    assert rename(admin, current, "不应保存").status_code == 404
    apply(admin, restore_path(plan), bin_for(admin)["items"][0])
    restored = details(planner, plan)
    assert restored["title"] == title and restored["current_id"] == current["current_id"]
    assert restored["warehouse"] == "ES_NSC" and restored["state"] == "RETURNED"
    response, = comparison(planner, third)["items"]
    assert response["source_seq"] == 1 and not response["returned"]
    assert response["reason"] == "核对在途后减少补货量"
    main, audit = sheets(planner, third, scope="filtered", filter="feedback")
    assert set(main) == {"TEST-2"} and main["TEST-2"]["复审备注"] == response["reason"]
    assert audit["TEST-2"]["退回意见版本"] == "V1" and not audit["TEST-2"]["审核人"]
