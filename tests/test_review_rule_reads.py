"""Keep full rule trial reports out of interactive plan requests."""

from sqlalchemy import event, inspect

from backend.db import SessionLocal, engine
from backend.plans.calculation import active_rule
from backend.snapshot_scope import EUROPE
from test_api import P, claim, clients, post
from test_planner_reference import ok
from test_transport_adjustments import import_sheet, workbook
from test_v4_1211 import create_v4_draft


def test_review_does_not_read_trial_reports(clients):
    planner, reviewer = clients[:2]
    pkg, _, path = create_v4_draft(planner)
    ok(import_sheet(planner, path, workbook(pkg)))
    draft = ok(planner.get(P + path))
    rid = draft["items"][0]["id"]
    values = {"reason_code": "特殊物料", "reason": "核实数量", "air_reason": "急件"}
    edit = ok(planner.patch(P + path + "/items", json={
        "revision": draft["revision"], "changes": [{"id": rid, "values": values}],
    }))
    ok(post(planner, path + "/submit", {"revision": edit["revision"]}))
    version = claim(reviewer, path)
    proof = {"changes": [{"material_code": "TEST"}]}
    with SessionLocal.begin() as db:
        active_rule(db, "UK_MAIN").proof = proof

    queries = []

    def track(conn, cursor, statement, params, context, many):
        sql = " ".join(statement.lower().split())
        if sql.startswith("select ") and " from rules " in sql:
            queries.append(sql)

    event.listen(engine, "before_cursor_execute", track)
    try:
        table = ok(post(reviewer, path + "/table", {}))
        assert table["latest_rule_name"] == version["latest_rule_name"]
        assert any("rules.package" in query for query in queries)
        assert all("rules.package" not in query for query in queries if "rules.active =" in query)
        item = path + "/items/" + rid
        ok(reviewer.get(P + item + "?with_context=true"))
        ok(post(reviewer, path + "/column-options/material_name", {}))
        ok(post(reviewer, path + "/table-rows", {"revision": table["revision"], "ids": [rid], "positions": [0]}))
        trial = ok(post(reviewer, item + "/adjusted-advice", {"adjusted_air": 0}))
        saved = ok(post(reviewer, path + "/reviews", {
            "revision": table["revision"], "decision": "APPROVED", "ids": [rid],
            "adjusted_air": 0, "table_view": {},
        }))
        assert saved["table"]["items"][0]["decision"]["adjusted_advice"] == trial["advice"]
        with SessionLocal() as db:
            assert "package" in inspect(active_rule(db, EUROPE, header_only=True)).unloaded
    finally:
        event.remove(engine, "before_cursor_execute", track)

    assert not [query for query in queries if "rules.proof" in query]
    with SessionLocal() as db:
        rule = active_rule(db, "UK_MAIN")
        assert "proof" not in inspect(rule).unloaded
        assert rule.proof == proof
