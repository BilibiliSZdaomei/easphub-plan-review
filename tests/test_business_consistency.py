"""Business regressions across draft, confirmation, approval, valuation and order ledgers."""
from copy import deepcopy
from io import BytesIO

import pytest
from openpyxl import load_workbook

from backend.adapters import parse_file
from backend.db import Job, SessionLocal, Version
from backend.rules import calculate, default_package, pending_plan_result
from test_api import P, clients, current, post
from test_dms import publish
from test_export_layout import export_bytes, workbook_bytes
from test_optimization import bound
from test_plan_reference import install_reference
from test_planner_reference import ok
from test_quantity_rounds import patch, review, submit, table
from test_v4_1217 import create_v4_draft, example_book, import_file


def draft(p):
    _, batch, path = create_v4_draft(p)
    import_file(p, path, example_book())
    return batch, path


def add(p, path, *codes):
    revision = ok(p.get(P + path))["revision"]
    return post(p, path + "/items", dict(revision=revision, items=[
        dict(material_code=code, material_name="普通部件", sea_plan_qty="1",
             reference=dict(current_sales=0, shortage_qty=0, on_hand_qty=0, open_order_net_qty=0))
        for code in codes
    ]))


def update(p, path, contents):
    state = ok(p.get(P + path))
    job = bound(p, state, contents.encode("utf-8-sig"), "qty.csv")
    action = dict(version_id=state["id"], revision=state["revision"], mode="update_quantities")
    impact = ok(post(p, job + "/impact", action))
    ok(post(p, job + "/commit", action))
    return impact


def item(user, path, code):
    rid = table(user, path)[code]["id"]
    return ok(user.get(P + path + "/items/" + rid + "?with_context=true"))


def test_duplicate_materials_cannot_reach_the_order_ledger(clients):
    p, r = clients[:2]
    batch, path = draft(p)
    rev = ok(p.get(P + path))["revision"]
    assert add(p, path, " test-2 ").status_code == 422
    assert add(p, path, "NEW-A", "new-a").status_code == 422
    assert ok(p.get(P + path))["revision"] == rev
    ok(add(p, path, "001", "1"))
    claimed = submit(p, r, path)
    ok(post(r, path + "/finalize", {"revision": claimed["revision"]}))
    rows = ok(p.get(P + "/batches/" + batch["id"] + "/orders"))["rows"]
    assert len(rows) == len({row["code"].casefold() for row in rows}) == 7
    assert {row["code"] for row in rows} >= {"TEST-2", "001", "1"}
    raw = "物料号,海运计划\np1,2\nP1,3\n".encode("utf-8-sig")
    assert [issue["row"] for issue in parse_file(raw, "qty.csv", "plan")["issues"]] == [2, 3]


@pytest.mark.parametrize("submitted", [False, True])
def test_preexisting_duplicate_is_blocked_without_rewriting_history(clients, submitted):
    p, r = clients[:2]
    batch, path = draft(p)
    if submitted:
        submit(p, r, path)
    with SessionLocal.begin() as db:
        version = db.get(Version, batch["current_id"])
        rows = deepcopy(version.items)
        rows[1]["input"]["material_code"] = rows[0]["input"]["material_code"].lower()
        version.items = rows
    user = r if submitted else p
    state = ok(user.get(P + path))
    if not submitted:
        assert p.get(P + path + "/confirmation").status_code == 422
    result = post(user, path + ("/finalize" if submitted else "/submit"), {"revision": state["revision"]})
    assert result.status_code == 422 and "重复" in result.text
    assert ok(user.get(P + path))["revision"] == state["revision"]
    assert p.get(P + "/batches/" + batch["id"] + "/orders").status_code == 404


def test_snapshot_case_change_updates_one_line_and_preserves_codes(clients):
    p = clients[0]
    _, state = current(p)
    path = "/versions/" + state["id"]
    original = state["items"][0]
    code = original["input"]["material_code"]
    info = update(p, path, "物料号,海运计划\n" + code.swapcase() + ",42\n")
    assert info["updated"] == 1 and not info["added"] and not info["removed"]
    saved = item(p, path, code)
    assert saved["id"] == original["id"] and saved["input"]["sea_plan_qty"] == "42"
    assert saved["input"]["air_plan_qty"] == original["input"]["air_plan_qty"]


def test_percent_and_negative_are_not_planned_units(clients):
    p = clients[0]
    _, path = draft(p)
    original = item(p, path, "TEST-2")
    rev = ok(p.get(P + path))["revision"]
    for field in ("sea_plan_qty", "air_plan_qty"):
        for bad in ("100%", "50％", "-1"):
            if bad != "-1":
                assert patch(p, path, original["id"], **{field: bad}).status_code == 422
            added = dict(material_code="NEW", reference={"current_sales": 0, "shortage_qty": 0}, **{field: bad})
            assert post(p, path + "/items", dict(revision=rev, items=[added])).status_code == 422
        invalid = {**original["input"], field: "100%"}
        for result in (calculate(invalid, default_package("V4")), pending_plan_result(invalid)):
            assert result["future_qty"] is None and result["data_status"] == "ERROR"
    assert ok(p.get(P + path))["revision"] == rev
    ok(patch(p, path, original["id"], sea_plan_qty="-1"))
    rev = ok(p.get(P + path))["revision"]
    errors = ok(post(p, path + "/issue-preview", {"revision": rev, "group": "required"}))
    assert errors["counts"]["required"] == 1 and errors["rows"][0]["id"] == original["id"]
    assert p.get(P + path + "/confirmation").status_code == 422
    assert post(p, path + "/submit", {"revision": rev}).status_code == 422
    ok(patch(p, path, original["id"], sea_plan_qty="0"))
    assert item(p, path, "TEST-2")["result"]["future_qty"] == "2"


def test_recalculated_air_restriction_reopens_only_the_affected_approval(clients):
    p, r = clients[:2]
    _, path = draft(p)
    submit(p, r, path)
    ids = {code: row["id"] for code, row in table(r, path).items()}
    review(r, path, [ids["TEST-6"], ids["TEST-3"]], "APPROVED")
    decision = review(r, path, [ids["TEST-2"]], "REJECTED")
    vid = ok(post(r, path + "/return", dict(revision=decision["revision"])))["version_id"]
    second = "/versions/" + vid
    previous = item(p, second, "TEST-6")
    assert previous["decision"] and previous["result"]["air_allowed"] == "无数据"
    stale = ok(p.get(P + second + "/confirmation"))
    publish(r, ("dms.csv", "物料编码,DMS备件名称,不可运输方式\nTEST-6,测试六,AIR\n".encode("utf-8-sig")))
    fresh = ok(p.get(P + second + "/confirmation"))
    assert (stale["unreviewed"], fresh["unreviewed"]) == (3, 4)
    assert post(p, second + "/submit", {"revision": stale["revision"],
                                        "issue_hash": stale["issue_hash"]}).status_code == 409
    assert item(p, second, "TEST-6")["decision"] == previous["decision"]
    active = submit(p, r, second)
    changed = item(r, second, "TEST-6")
    assert changed["result"]["air_allowed"] == "否" and changed["decision"] is None
    assert changed["return_response"] == "basis" and active["summary"]["reviewed"] == 1
    assert item(r, second, "TEST-3")["decision"] == item(p, path, "TEST-3")["decision"]
    assert item(p, path, "TEST-6")["result"]["air_allowed"] == "无数据"
    assert item(p, path, "TEST-6")["decision"] == previous["decision"]
    compare = ok(r.get(P + second + "/responses", params={"revision": active["revision"]}))
    assert compare["counts"]["basis"] == 1 and compare["carried"] == 1
    book = load_workbook(BytesIO(export_bytes(r, vid)), data_only=True)
    by_code = {row[0]: row for row in book["审核表"].iter_rows(min_row=2, values_only=True)}
    assert by_code["TEST-6"][29] == "否" and by_code["TEST-6"][41] == "待复审"
    book.close()


@pytest.mark.parametrize("by_file, legacy", [(True, False), (False, False), (True, True), (False, True)])
def test_additions_use_private_prices_volume_and_restrictions(clients, by_file, legacy):
    p = clients[0]
    _, batch, path = create_v4_draft(p)
    book = load_workbook(BytesIO(install_reference()))
    book["价格"]["M4"], book["价格"]["N4"], book["体积"]["AM4"] = 80, 72.5, 5000
    book["价格"]["A6"], book["价格"]["M6"] = "NEW-A", 90
    book["体积"]["A6"], book["体积"]["AM6"], book["体积"]["AZ6"] = "NEW-A", 9000, "AIR"
    # The published restriction for 000009 must still take precedence over a local change.
    book["体积"]["AZ4"] = "SEA"
    import_file(p, path, workbook_bytes(book))
    if legacy:
        with SessionLocal.begin() as db:
            row = db.get(Version, batch["current_id"]).items[0]
            job = db.get(Job, row["input"]["reference_book"]["job_id"])
            old = deepcopy(job.result)
            old.pop("catalog_air_indexed", None)
            for pair, fields, euro in old["catalog_edits"].values():
                del pair[2:]
            job.result = old
    if by_file:
        info = update(p, path, "物料号,海运计划\n000009,1\nNEW-A,1\n")
        assert set(info["added"]) == {"000009", "NEW-A"}
    else:
        ok(add(p, path, "000009", "NEW-A"))
    for code, values in {"000009": ("80", "72.5", "5000"), "NEW-A": ("90", "80.46", "9000")}.items():
        saved = item(p, path, code)
        context = saved["quantity_context"]
        assert tuple(context[k] for k in ("fob_usd", "fob_eur", "pack_cm3")) == values
        assert saved["result"]["air_allowed"] == "否"
        assert saved["input"]["air_plan_qty"] == "0"
    info = ok(p.get(P + path + "/overview"))
    assert [info[k] for k in ("total_usd", "total_eur", "total_m3")] == ["230", "206.6", "0.134"]
    _, _, other = create_v4_draft(p)
    ok(add(p, other, "000009", "NEW-A"))
    assert item(p, other, "000009")["quantity_context"]["fob_usd"] == "75"
    assert item(p, other, "NEW-A")["result"]["air_allowed"] == "无数据"


@pytest.mark.parametrize("change", ["same", "price", "quantity"])
def test_workbook_reupload_only_reopens_real_changes(clients, change):
    p, r = clients[:2]
    _, _, path = create_v4_draft(p)
    blob = install_reference()
    import_file(p, path, blob)
    submit(p, r, path)
    rows = table(r, path)
    review(r, path, [rows[c]["id"] for c in ("TEST-2", "TEST-3")], "APPROVED")
    done = review(r, path, [rows["TEST-4"]["id"]], "REJECTED")
    vid = ok(post(r, path + "/return", dict(revision=done["revision"])))["version_id"]
    second = "/versions/" + vid
    if change == "price":
        book = load_workbook(BytesIO(blob))
        book["价格"]["M3"] = 17
        blob = workbook_bytes(book)
    if change == "quantity":
        book = load_workbook(BytesIO(export_bytes(p, vid)))
        target = next(cell.row for cell in book.active["A"] if cell.value == "TEST-2")
        book.active[f"AQ{target}"] = 5
        blob = workbook_bytes(book)
    import_file(p, second, blob)
    pending = ok(p.get(P + second + "/confirmation"))
    assert pending["unreviewed"] == (3 if change == "same" else 4)
    state = submit(p, r, second)
    changed = item(r, second, "TEST-2")
    assert bool(changed["decision"]) == (change == "same")
    assert changed["return_response"] == {"same": "same", "price": "basis", "quantity": "quantity"}[change]
    assert item(r, second, "TEST-3")["decision"] == item(p, path, "TEST-3")["decision"]
    assert item(r, second, "TEST-4")["return_response"] == "unanswered"
    report = ok(r.get(P + second + "/responses", params={"revision": state["revision"]}))
    assert report["carried"] == (2 if change == "same" else 1)
    assert report["counts"].get("basis", 0) == int(change == "price")
    if change == "quantity":
        assert changed["result"]["future_qty"] == "7"
    if change == "price":
        assert changed["result"]["v4_basis"]["fob_usd"] == "17"


@pytest.mark.parametrize("installed", [False, True])
def test_older_rules_never_take_newer_catalogs_for_missing_volumes(clients, installed):
    from backend import v4, v4_sources as vs
    from backend.db import Rule

    p, r = clients[:2]
    package, batch, path = create_v4_draft(p)
    with SessionLocal.begin() as db:
        vs.store(db, (vs.SOURCE_1217, vs.pack({"test-2": ["5", "10000"]})[1], 1))
        if installed:
            vs.store(db, (vs.BASELINE_SOURCE, vs.pack({"other": ["4", "7000"]})[1], 1))
        rule = db.get(Rule, db.get(Version, batch["current_id"]).rule_id)
        rule.package = {**package, "v4_source": vs.BASELINE_SOURCE, "v4_revision": v4.FIRST_REVISION,
                        "params": {k: v for k, v in package["params"].items() if k != v4.TREND_RATIO}}
    book = load_workbook(BytesIO(example_book()))
    del book["体积"]
    import_file(p, path, workbook_bytes(book))
    context = item(p, path, "TEST-2")["quantity_context"]
    assert context["fob_usd"] is None and context["pack_cm3"] is None
    assert ok(p.get(P + path + "/overview"))["total_m3"] is None
    quantities = ok(p.get(P + path + "/confirmation"))["quantities"]
    assert quantities["matched"] == 0 and quantities["volume"] is None and quantities["partial"]
    state = submit(p, r, path)
    ok(post(r, path + "/finalize", {"revision": state["revision"]}))
    assert ok(p.get(P + path + "/overview?scope=released"))["total_m3"] is None


def test_overview_never_adds_unlike_units_or_returns_partial_quantities_as_complete(clients):
    p = clients[0]
    _, state = current(p)
    with SessionLocal.begin() as db:
        version = db.get(Version, state["id"])
        rows = deepcopy(version.items[:3])
        for row, uom, sea, air in zip(rows, ["PCS", "EA", "L"], ["2", "3", "4.5"], ["1", "?", "2"]):
            row["input"].update(uom=uom, sea_plan_qty=sea, air_plan_qty=air)
        version.items = rows
    path = "/versions/" + state["id"]
    info = ok(p.get(P + path + "/overview"))
    assert info["sea_qty"] is None and info["air_qty"] is None and info["invalid_qty_rows"] == 1
    assert info["freight_units"] == {"sea": {"pcs": "5", "L": "4.5"}, "air": {"pcs": None, "L": "2"}}
    confirmed = ok(p.get(P + path + "/confirmation"))["quantities"]
    assert all(confirmed[mode] == info["freight_units"][mode] for mode in ("sea", "air"))


@pytest.mark.parametrize("adjustment", ["blank", "zero", "revision_only"])
def test_removed_then_reimported_sku_uses_last_submission_per_transport(clients, adjustment):
    from test_quantity_rounds import amounts

    p, r = clients[:2]
    blob = example_book()
    _, _, path = create_v4_draft(p)
    import_file(p, path, blob)

    def send_back(path):
        submit(p, r, path)
        ids = [row["id"] for row in table(r, path).values()]
        done = review(r, path, ids, "REJECTED")
        return "/versions/" + ok(post(r, path + "/return", dict(revision=done["revision"])))["version_id"]

    second = send_back(path)
    rid = table(p, second)["TEST-2"]["id"]
    ok(patch(p, second, rid, adjusted_plan="6", adjusted_air="1"))
    third = send_back(second)
    assert item(r, second, "TEST-3")["return_response"] == "unanswered"
    assert not table(p, third)["TEST-3"].get("return_response")
    revision = ok(p.get(P + third))["revision"]
    ok(p.request("DELETE", P + third + "/items", json={"revision": revision, "ids": [rid]}))
    if adjustment == "revision_only":
        info = update(p, third, "物料号,海运调整后数量,空运调整后数量\ntest-2,,0\n")
        assert info["effective_preview"] == [{"code": "test-2", "sea": "6", "air": "0"}]
        expected = ["10", "2", "6", "0", "6"]
    else:
        if adjustment == "zero":
            book = load_workbook(BytesIO(blob))
            book.active["AQ2"] = 0
            blob = workbook_bytes(book)
        import_file(p, third, blob)
        expected = ["10", "2", "0", "1", "1"] if adjustment == "zero" else ["10", "2", "6", "1", "7"]
    code = "test-2" if adjustment == "revision_only" else "TEST-2"
    added = table(p, third)[code]
    assert amounts(added) == expected
    assert not added.get("decision") and added["id"] != rid
    if adjustment != "revision_only":
        submit(p, r, third)
        assert item(r, third, code)["result"]["future_qty"] == expected[-1]
    assert amounts(table(r, second)["TEST-2"]) == ["10", "2", "6", "1", "7"]


def test_pre_upgrade_quantity_addition_recovers_private_values_on_submission_only(clients):
    from backend.db import Rule
    from backend.plans.calculation import plan_result

    p, r = clients[:2]
    _, batch, path = create_v4_draft(p)
    book = load_workbook(BytesIO(install_reference()))
    book["价格"]["M4"], book["价格"]["N4"], book["体积"]["AM4"] = 80, 72.5, 5000
    import_file(p, path, workbook_bytes(book))
    update(p, path, "物料号,海运计划\n000009,1\n")
    with SessionLocal.begin() as db:
        version = db.get(Version, batch["current_id"])
        rows = deepcopy(version.items)
        target = next(row for row in rows if row["input"]["material_code"] == "000009")
        inp = target["input"]
        inp.update(reference_origin="planner", current_sales="0", shortage_qty="0",
                   on_hand_qty="0", open_order_net_qty="0")
        for key in ("v4_lookup", "lookup_fields", "lookup_eur", "lookup_state", "lookup_checks"):
            inp.pop(key, None)
        inp["reference_book"].pop("addition_checked", None)
        job = db.get(Job, inp["reference_book"]["job_id"])
        old = deepcopy(job.result)
        old.pop("catalog_air_indexed", None)
        job.result = old
        target["result"] = plan_result(inp, db.get(Rule, version.rule_id), version.snapshot_id)
        version.items = rows
    confirmation = ok(p.get(P + path + "/confirmation"))
    assert confirmation["quantities"]["volume"] == "0.125"
    assert item(p, path, "000009")["result"]["v4_basis"]["unit_cm3"] == "210"
    submit(p, r, path)
    result = item(r, path, "000009")
    assert result["result"]["v4_basis"]["unit_cm3"] == "5000"
    assert result["quantity_context"]["fob_usd"] == "80"
    assert result["quantity_context"]["fob_eur"] == "72.5"


@pytest.mark.parametrize("release", ["finalize", "split", "return_bad"])
def test_legacy_invalid_quantity_must_be_returned_instead_of_ordered(clients, release):
    p, r = clients[:2]
    batch, path = draft(p)
    submit(p, r, path)
    with SessionLocal.begin() as db:
        version = db.get(Version, batch["current_id"])
        rows = deepcopy(version.items)
        rows[0]["input"]["sea_plan_qty"] = "100%"
        version.items = rows
    bad_code = rows[0]["input"]["material_code"]
    if release == "finalize":
        state = ok(r.get(P + path))
        result = post(r, path + "/finalize", dict(revision=state["revision"]))
    else:
        rejected = rows[0 if release == "return_bad" else -1]["id"]
        review(r, path, [row["id"] for row in rows if row["id"] != rejected], "APPROVED")
        state = review(r, path, [rejected], "REJECTED")
        result = post(r, path + "/return", dict(revision=state["revision"], mode="release_approved"))
    orders = p.get(P + "/batches/" + batch["id"] + "/orders")
    if release == "return_bad":
        assert result.status_code == 200 and orders.status_code == 200
        assert len(orders.json()["rows"]) == len(rows) - 1
        assert all(row["code"] != bad_code for row in orders.json()["rows"])
        path = "/versions/" + result.json()["version_id"]
        ok(patch(p, path, rows[0]["id"], adjusted_plan="1"))
        submit(p, r, path)
        assert item(r, path, bad_code)["result"]["future_qty"] == "3"
    else:
        assert result.status_code == 422 and bad_code in result.text
        assert ok(r.get(P + path))["revision"] == state["revision"]
        assert orders.status_code == 404
