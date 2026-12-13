"""Performance contracts based on actual work, independent of the speed of a test host."""

from types import SimpleNamespace

import pytest
from sqlalchemy import inspect, create_mock_engine
from sqlalchemy.dialects import mysql


from backend import plan_table, review_columns, version_rows, work_analysis, work_evidence, work_rounds
from backend.db import Version, engine
from backend.table_query import column_choices
import test_api
from test_api import post
from test_split_review import ok
from test_work_analysis import begin
from test_work_records import report

clients = test_api.clients


def test_project_only_committed_unfiltered_rows_once_per_revision(clients, monkeypatch):
    _, reviewer, _, outsider = clients
    _, _, base, rev, ids = begin(clients)
    monkeypatch.setattr(version_rows, "_cache", version_rows.RevisionRows())
    calls = []

    def track(module, name):
        original = getattr(module, name)

        def wrapped(rows):
            calls.append((name, len(rows)))
            return original(rows)

        monkeypatch.setattr(module, name, wrapped)

    track(plan_table, "review_group_progress")
    track(review_columns, "_month_sources")
    first = ok(post(reviewer, base + "/table?page_size=1", {}))
    second = ok(post(reviewer, base + "/table?page_size=1&page=2", {}))
    assert first["items"] != second["items"]
    assert first["review_groups"] == second["review_groups"]
    assert calls == [("review_group_progress", len(ids)), ("_month_sources", len(ids))]
    assert post(outsider, base + "/table", {}).status_code == 403

    selected = ok(post(reviewer, base + "/table?q=no-matching-part", {}))
    assert not selected["review_groups"] and not selected["items"]
    assert ok(post(reviewer, base + "/table?page_size=1", {})) == first
    ok(post(reviewer, base + "/reviews", dict(revision=rev, ids=ids[:1], decision="APPROVED")))
    latest = ok(post(reviewer, base + "/table?page_size=1", {}))
    assert latest["review_groups"]["all"]["reviewed"] == 1
    assert latest["handoff"]["pending"] == len(ids) - 1
    assert len(calls) == 5
    monkeypatch.setattr(version_rows, "_cache", version_rows.RevisionRows())
    assert ok(post(reviewer, base + "/table?page_size=1", {})) == latest


def test_product_summary_never_rebuilds_full_line_records(clients, monkeypatch):
    _, reviewer, admin, _ = clients
    _, v, base, rev, ids = begin(clients)

    def unexpected(*args, **kwargs):
        pytest.fail("Unnecessary line or volume work")

    for module, name in (
        (work_analysis, "Record"),
        (work_analysis, "flags"),
        (work_evidence, "volumes_as_of"),
        (work_evidence, "transport_quantities"),
    ):
        monkeypatch.setattr(module, name, unexpected)

    def read(key, **filters):
        return report(admin, "combined", "team", analysis=key, **filters)

    empty = read("experience")
    assert empty["analysis"]["eligible"] == 1
    assert not empty["analysis"]["groups"]
    assert read("outcomes")["analysis"]["total"]["lines"] == 0
    assert read("versions", material="not-a-grade")["analysis"]["eligible"] == 0

    ok(
        post(
            reviewer,
            "/work-records/visits/" + v["id"],
            dict(visit="b" * 32, sequence=1, build=74, totals=dict(actions=3, saves=2)),
        )
    )
    for decision in ("APPROVED", "REJECTED"):
        result = ok(
            post(
                reviewer,
                base + "/reviews",
                dict(revision=rev, ids=ids[:1], decision=decision, reason="check"),
            )
        )
        rev = result["revision"]
    latest = read("versions")
    assert latest["options"] == empty["options"]
    usage = latest["analysis"]["total"]["usage"]
    assert (usage["decided"], usage["revised"], usage["extra"]) == (1, 1, 1)
    ok(post(reviewer, base + "/undo", dict(revision=rev)))
    usage = read("experience")["analysis"]["total"]["usage"]
    assert (usage["decided"], usage["revised"], usage["extra"]) == (1, 0, 0)


def test_round_chunking_caps_raw_payload_and_preserves_submission_order():
    counts = [1, 4, 6, 2, 9, 16, None, 3, 1, 1, 3]
    headers = [
        SimpleNamespace(Version=SimpleNamespace(row_counts={"total": n} if n else None)) for n in counts
    ]
    chunks = list(work_rounds.round_chunks(headers, max_rows=10, max_versions=3))
    assert [len(group) for group in chunks] == [2, 2, 1, 1, 1, 3, 1]
    assert [h for group in chunks for h in group] == headers


def test_direct_choices_keep_merged_basis_and_numeric_normalization():
    rows = [
        {"input": {"material_code": code, "on_hand_qty": raw}, "result": result}
        for code, raw, result in [
            ("ABC", "01.00", {}),
            ("abc", 12, {"master_basis": {"values": {"on_hand_qty": "1"}}}),
            ("def", 12, {"on_hand_qty": None}),
        ]
    ]
    for column in ("on_hand_qty", "material_code"):
        fast = column_choices(rows, column, "", "all", {}, "APPROVED")
        full = column_choices(rows, column, "", "all", {"material_code": {"contains": ""}}, "APPROVED")
        assert fast == full
    assert [
        (r["value"], r["count"]) for r in column_choices(rows, "on_hand_qty", "", "all", {}, "APPROVED")
    ] == [("1", 2), ("", 1)]


def test_sqlite_header_index_excludes_item_payload(clients):
    indices = {i["name"]: i["column_names"] for i in inspect(engine).get_indexes("versions")}
    columns = indices["ix_versions_header"]
    assert columns[:2] == ["batch_id", "id"]
    assert set(columns) == set(Version.__table__.columns.keys()) - {"items"}
    sql = []
    mock = create_mock_engine(
        "mysql+pymysql://",
        lambda stmt, *_args, **_kw: sql.append(str(stmt.compile(dialect=mysql.dialect()))),
    )
    Version.__table__.create(mock, checkfirst=False)
    assert any("CREATE TABLE" in stmt for stmt in sql)
    assert not any("ix_versions_header" in stmt for stmt in sql)


def test_resume_only_for_assigned_partial_review_without_explicit_filters(clients):
    planner, reviewer, admin, _ = clients
    _, _, base, rev, ids = begin(clients)
    table = base + "/table"
    assert ok(post(reviewer, table + "?resume=true", {})) == ok(post(reviewer, table, {}))
    rev = ok(post(reviewer, base + "/reviews", dict(revision=rev, ids=ids[:1], decision="APPROVED")))[
        "revision"
    ]
    resumed = ok(post(reviewer, table + "?resume=true", {}))
    assert resumed.pop("resumed") is True
    assert resumed == ok(post(reviewer, table + "?filter=pending", {}))
    assert resumed["total"] == len(ids) - 1
    assert ids[0] not in {r["id"] for r in resumed["items"]}
    for client in (planner, admin):
        assert ok(post(client, table + "?resume=true", {})) == ok(post(client, table, {}))
    for query in ("filter=reviewed", "q=no-match", "page=2", "sort_key=material_code"):
        assert ok(post(reviewer, table + "?resume=true&" + query, {})) == ok(
            post(reviewer, table + "?" + query, {})
        )
    ok(post(reviewer, base + "/reviews", dict(revision=rev, ids=ids[1:], decision="APPROVED")))
    assert ok(post(reviewer, table + "?resume=true", {})) == ok(post(reviewer, table, {}))
