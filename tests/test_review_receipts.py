"""Performance invariants for receipts, independent of host timing."""

from types import SimpleNamespace
from uuid import uuid4

from backend.plans import counts
from test_api import P, clients
from test_work_analysis import begin


def test_receipt_negotiates_before_write_and_replays_same_page(clients):
    reviewer = clients[1]
    _, _, path, revision, ids = begin(clients)
    data = dict(revision=revision, ids=ids[:1], decision="REJECTED",
                reason="请核对调整后的数量" * 180, only_pending=True, table_view={"page_size": 100})
    key = uuid4().hex

    def save(encoding):
        return reviewer.post(P + path + "/reviews", json=data,
                             headers={"Idempotency-Key": key, "Accept-Encoding": encoding})

    assert save("gzip;q=0, identity;q=0").status_code == 406
    assert reviewer.get(P + path + "/review-head").json()["revision"] == revision
    zipped = save("gzip")
    plain = save("identity")
    assert zipped.status_code == plain.status_code == 200
    assert zipped.headers["content-encoding"] == "gzip"
    assert "accept-encoding" in zipped.headers["vary"].lower()
    assert "content-encoding" not in plain.headers
    assert int(zipped.headers["content-length"]) < len(plain.content)
    assert zipped.json() == plain.json()
    table = plain.json()["table"]
    assert table["revision"] == revision + 1 and table["summary"]["reviewed"] == 1
    assert any(row["decision"] and row["decision"]["reason"] == data["reason"] for row in table["items"])
    assert reviewer.post(P + path + "/reviews", json=data,
                         headers={"Idempotency-Key": uuid4().hex}).status_code == 409


def test_review_totals_match_recount_without_rechecking_unchanged_materials(monkeypatch):
    item = dict(input={}, result=dict(errors=[], data_status="OK", quantity_status="WITHIN",
                                     review_mode="AUTO", manual_flags=[]))
    rows = [dict(item, id=str(i), decision=None) for i in range(160)]
    calls = []
    monkeypatch.setattr(counts, "submission_issues", lambda source, result: calls.append(source))
    version = SimpleNamespace(items=rows, row_counts=counts.summary(rows))
    changes = [("APPROVED", "EXCEPTION_APPROVED"), ("REJECTED", "RETURNED"),
               ("EXCEPTION_APPROVED", "BATCH_APPROVED"), (None, None)]
    for statuses in changes:
        after = list(version.items)
        positions = [0, 159]
        for i, status in zip(positions, statuses):
            after[i] = dict(after[i], decision={"status": status} if status else None)
        calls.clear()
        actual = counts.review_counts(version, after, positions)
        assert len(calls) <= 2 * len(positions)
        assert actual == counts.summary(after)
        assert version.row_counts == counts.summary(version.items)
        version = SimpleNamespace(items=after, row_counts=actual)
    for missing in (None, {"total": len(rows)}, dict(version.row_counts, reviewed=1)):
        version.row_counts = missing
        assert counts.review_counts(version, rows, [0]) == counts.summary(rows)
