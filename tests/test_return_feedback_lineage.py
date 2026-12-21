"""A return notice, an earlier rejection and a live decision have different authors and effects."""
from copy import deepcopy
from io import BytesIO

import pytest
from openpyxl import load_workbook

from backend.db import SessionLocal, Version
from backend.rules import REASON_LABELS
from scripts.check_return_feedback import inspect_plan
from test_api import P, clients, post
from test_export_layout import export_bytes, workbook_bytes
from test_planner_reference import ok
from test_quantity_rounds import patch, submit, table
from test_review_handoff import another_reviewer
from test_v4_1217 import create_v4_draft, example_book, import_file


def start(p, r):
    _, batch, path = create_v4_draft(p)
    import_file(p, path, example_book())
    submit(p, r, path)
    return batch, path, {code: row["id"] for code, row in table(r, path).items()}


def decide(r, path, ids, status="REJECTED", reason="", **options):
    revision = ok(r.get(P + path))["revision"]
    return ok(post(r, path + "/reviews", dict(
        revision=revision, ids=ids, decision=status, reason=reason, air_confirmed=True, **options
    )))


def send_back(r, path, split=False):
    revision = ok(r.get(P + path))["revision"]
    action = dict(revision=revision, ids=[], mode="release_approved" if split else "return", reason="整单复核")
    return "/versions/" + ok(post(r, path + "/return", action))["version_id"]


def comparison(p, path):
    return ok(p.get(P + path + "/responses", params={"revision": ok(p.get(P + path))["revision"]}))


def sheets(p, path, **options):
    book = load_workbook(BytesIO(export_bytes(p, path.split("/")[-1], **options)), data_only=True)
    results = []
    for name in ("审核表", "计划审核结果"):
        header = [cell.value for cell in book[name][1]]
        results.append({line[0]: dict(zip(header, line)) for line in
                        book[name].iter_rows(min_row=2, values_only=True)})
    book.close()
    return results


def test_repeated_full_returns_keep_feedback_without_turning_it_into_work_or_a_quantity(clients):
    p, r, _, other = clients
    batch, first, ids = start(p, r)
    decide(r, first, [ids["TEST-2"]], reason="=核对在途", adjusted_plan=4)
    decide(r, first, [ids["TEST-3"]], reason_code="补货节奏")
    decide(r, first, [ids[c] for c in ("TEST-4", "TEST-5", "TEST-6")], "APPROVED")
    second = send_back(r, first, True)
    origin = ok(p.get(P + second + "/items/" + ids["TEST-2"]))["previous_decision"]
    ok(patch(p, second, ids["TEST-2"], sea_plan_qty="7"))
    path = second
    for seq in (3, 4):
        submit(p, r, path)
        path = send_back(r, path)
        page = ok(post(p, path + "/table?filter=feedback", {}))
        assert page["seq"] == seq and page["total"] == page["feedback_counts"]["history"] == 2
        assert page["summary"]["reviewed"] == page["summary"]["return_requested"] == 0
        assert ok(post(p, path + "/table?filter=returned", {}))["total"] == 0
        diff = comparison(p, path)
        assert diff["counts"] == {"same": 2} and diff["pending"] == 2 and not diff["carried"]
        assert {i["source_seq"] for i in diff["items"]} == {1}
        assert {i["reason"] for i in diff["items"]} == {"=核对在途", REASON_LABELS["补货节奏"]}
        assert all(not i["returned"] and i["trial"] is None for i in diff["items"])
        detail = ok(p.get(P + path + "/items/" + ids["TEST-2"]))
        assert not detail.get("decision") and detail["previous_decision"] == origin
        assert detail["input"]["sea_plan_qty"] == "7"
        assert detail["return_feedback"]["reviewed_at"] == origin["reviewed_at"]
        assert detail["table_values"]["review_note"] == "=核对在途"
        assert other.get(P + path + "/items/" + ids["TEST-2"]).status_code == 403
    assert ok(p.get(P + "/batches/" + batch["id"] + "/release-summary"))["total"]["rows"] == 3
    main, audit = sheets(p, path, scope="filtered", filter="feedback")
    assert set(main) == {"TEST-2", "TEST-3"}
    for code, expected in (("TEST-2", "=核对在途"), ("TEST-3", REASON_LABELS["补货节奏"])):
        assert main[code]["复审备注"] == expected
        assert main[code]["历史退回意见（含来源）"].startswith("V1 · ")
        assert audit[code]["退回意见版本"] == "V1" and audit[code]["历史退回意见"] == expected
        assert audit[code]["审核人"] is None and audit[code]["复审依据"] is None
        assert audit[code]["退回意见人"] == origin["reviewer_name"]
    book = load_workbook(BytesIO(export_bytes(p, path.split("/")[-1])))
    main = book["审核表"]
    assert main["AU2"].data_type == "s" and "V1" in main["AU2"].comment.text
    main["AU2"] = "不可信"
    main.cell(2, [c.value for c in main[1]].index("历史退回意见（含来源）") + 1, "伪造")
    import_file(p, path, workbook_bytes(book))
    assert table(p, path)["TEST-2"]["table_values"]["review_note"] == "=核对在途"


def test_new_reviewer_and_new_decision_do_not_inherit_the_rejection(clients):
    p, r, _, peer = clients
    _, first, ids = start(p, r)
    decide(r, first, [ids["TEST-2"], ids["TEST-3"]], reason="减少订货量")
    decide(r, first, [ids["TEST-4"]], "APPROVED", "按旧量批准")
    draft = send_back(r, first)
    ok(patch(p, draft, ids["TEST-4"], sea_plan_qty="6"))
    assert not table(p, draft)["TEST-4"]["table_values"].get("review_note")
    old = table(p, draft)["TEST-2"]["return_feedback"]["reviewer_name"]
    second_id = another_reviewer(peer)
    signed = submit(p, r, draft)
    ok(post(r, draft + "/transfer", dict(revision=signed["revision"], reviewer_id=second_id)))
    decide(peer, draft, [ids["TEST-2"]], "APPROVED")
    decide(peer, draft, [ids["TEST-3"]], reason="按最新库存重算")
    rows = table(peer, draft)
    assert not rows["TEST-2"]["table_values"].get("review_note")
    assert rows["TEST-3"]["table_values"]["review_note"] == "按最新库存重算"
    assert all(i["reason"] == "减少订货量" for i in comparison(peer, draft)["items"] if i["feedback"])
    main, audit = sheets(p, draft)
    assert main["TEST-2"]["复审备注"] is None
    assert audit["TEST-2"]["复审依据"] is None and audit["TEST-2"]["审核人"] == "第二复审人"
    assert audit["TEST-2"]["退回意见人"] == old != "第二复审人"
    third = send_back(peer, draft)
    rows = table(p, third)
    assert not rows["TEST-2"].get("return_feedback")
    assert rows["TEST-3"]["return_feedback"]["seq"] == 2
    assert rows["TEST-3"]["return_feedback"]["reviewer_name"] == "第二复审人"
    assert not rows["TEST-4"].get("return_feedback")
    assert ok(post(p, third + "/table?filter=feedback", {}))["total"] == 1


@pytest.mark.parametrize("copied", [False, True])
def test_pre_upgrade_drafts_resolve_across_gaps_without_writes_or_undo_loss(clients, copied):
    p, r = clients[:2]
    _, first, ids = start(p, r)
    decide(r, first, [ids["TEST-2"]], reason="最初意见")
    second = send_back(r, first)
    submit(p, r, second)
    third = send_back(r, second)
    submit(p, r, third)
    fourth = send_back(r, third)
    rid = ids["TEST-2"]
    with SessionLocal.begin() as db:
        for path in (second, third, fourth):
            v = db.get(Version, path.split("/")[-1])
            rows = deepcopy(v.items)
            for item in rows:
                item.pop("return_feedback", None)
                if path != second and not copied:
                    item["previous_decision"] = None
            v.items = rows
    rev = ok(patch(p, fourth, rid, sea_plan_qty="8"))["revision"]
    for _ in range(2):
        view = ok(post(p, fourth + "/table?filter=feedback", {}))
        assert view["revision"] == rev and view["total"] == 1 and view["undo"]
        window = ok(post(p, fourth + "/table-rows", {"revision": rev, "ids": [rid], "positions": [0]}))
        assert window["items"][0]["return_feedback"]["seq"] == 1
        assert ok(p.get(P + fourth + "/items/" + rid))["return_feedback"]["seq"] == 1
        assert comparison(p, fourth)["items"][0]["reason"] == "最初意见"
    main, audit = sheets(p, fourth)
    assert main["TEST-2"]["复审备注"] == "最初意见" and audit["TEST-2"]["退回意见版本"] == "V1"
    with SessionLocal() as db:
        draft = db.get(Version, fourth.split("/")[-1])
        assert draft.revision == rev and all("return_feedback" not in i for i in draft.items)
    ok(post(p, fourth + "/undo", {"revision": rev}))
    assert ok(p.get(P + fourth + "/items/" + rid))["input"]["sea_plan_qty"] == "10"
    assert p.get(P + fourth + "/responses", params={"revision": rev}).status_code == 409


def test_mixed_and_recreated_materials_do_not_share_feedback(clients):
    p, r = clients[:2]
    _, path, ids = start(p, r)
    decide(r, path, [ids["TEST-2"], ids["TEST-3"], ids["TEST-4"]], reason="旧意见")
    second = send_back(r, path)
    submit(p, r, second)
    decide(r, second, [ids["TEST-3"]], reason="新意见")
    third = send_back(r, second)
    assert ok(post(p, third + "/table?filter=feedback", {}))["total"] == 3
    assert ok(post(p, third + "/table?filter=returned", {}))["total"] == 1
    assert not table(p, third)["TEST-6"]["table_values"].get("review_note")
    rev = ok(p.get(P + third))["revision"]
    ok(p.request("DELETE", P + third + "/items", json={"revision": rev, "ids": [ids["TEST-4"]]}))
    import_file(p, third, example_book())
    rows = table(p, third)
    assert rows["TEST-4"]["id"] != ids["TEST-4"] and not rows["TEST-4"].get("return_feedback")
    assert not rows["TEST-4"]["table_values"].get("review_note")
    assert rows["TEST-2"]["return_feedback"]["seq"] == 1 and rows["TEST-3"]["return_feedback"]["seq"] == 2
    lines = [i for i in comparison(p, third)["items"] if i["code"] == "TEST-4"]
    assert {i["kind"] for i in lines} == {"removed", "added"}
    assert not next(i for i in lines if i["kind"] == "added")["reason"]


def test_rejection_with_no_comment_does_not_replace_an_earlier_note_or_author(clients):
    p, r = clients[:2]
    batch, first, ids = start(p, r)
    decide(r, first, [ids["TEST-2"]], reason="核对交期")
    second = send_back(r, first)
    submit(p, r, second)
    decide(r, second, [ids["TEST-2"]], adjusted_plan=3)
    page = ok(post(r, second + "/table", {}))
    assert page["feedback_counts"] == {"history": 1, "rejection_notes": 0}
    assert not table(r, second)["TEST-2"]["table_values"].get("review_note")
    third = send_back(r, second)
    entry = next(i for i in comparison(p, third)["items"] if i["code"] == "TEST-2")
    assert entry["source_seq"] == 1 and entry["reason"] == "核对交期" and entry["trial"] == "3"
    with SessionLocal() as db:
        audit = inspect_plan(db, batch["number"], 3)
        assert audit["history"] == 1 and audit["sources"] == {"V1": 1}
        assert audit["current_decisions"] == 0 and audit["change_requests"] == 1
        assert not db.new and not db.dirty
        assert inspect_plan(db, batch["number"], 1)["history"] == 0
        assert inspect_plan(db, batch["number"], 99) is None
