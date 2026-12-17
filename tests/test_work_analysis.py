from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from backend.db import Job, SessionLocal, Version
from backend.models import ReviewVisit, ReleaseObservation
import test_api
from test_api import P, claim, post, ready
from test_split_review import ok
from test_work_records import report

clients = test_api.clients


def lens(admin, key, **kwargs):
    return report(admin, "combined", "team", analysis=key, **kwargs)["analysis"]


def begin(clients):
    planner, reviewer, _, _ = clients
    batch, draft = ready(planner)
    base = "/versions/" + draft["id"]
    ok(post(planner, base + "/submit", {"revision": draft["revision"]}))
    rev = claim(reviewer, base)["revision"]
    return batch, draft, base, rev, [x["id"] for x in draft["items"]]


def test_measurements_privacy_builds_and_history(clients):
    planner, reviewer, admin, outsider = clients
    batch, v, base, rev, ids = begin(clients)
    n = len(ids)
    for dimension in (
        "tags",
        "material",
        "local",
        "transport",
        "value",
        "sales",
        "stock",
        "standard",
        "warehouse",
        "market",
        "signals",
        "formula",
    ):
        data = lens(admin, "materials", dimension=dimension)
        assert data["total"]["lines"] == n and sum(g["lines"] for g in data["groups"]) >= n
    assert report(outsider, analysis="materials")["analysis"]["total"]["lines"] == 0
    assert lens(admin, "versions")["groups"] == []
    assert lens(admin, "materials", size="large")["total"]["lines"] == 0
    assert lens(admin, "materials", warehouse="not-permitted")["total"]["lines"] == 0
    for key in ("experience", "versions", "outcomes"):
        assert (
            reviewer.get(P + "/work-records", params={"analysis": key, "role": "reviewer"}).status_code
            == 403
        )
        assert (
            admin.get(
                P + "/work-records",
                params={"analysis": key, "role": "combined", "scope": "team", "person": "id"},
            ).status_code
            == 403
        )
    path = "/work-records/visits/" + v["id"]
    body = dict(visit="a" * 32, sequence=1, build=73, totals=dict(actions=5, details=1))
    assert post(planner, path, body).status_code == 403
    assert post(admin, path, body).status_code == 403
    assert post(reviewer, path, {**body, "totals": dict(query="private")}).status_code == 422
    assert post(reviewer, path, {**body, "totals": dict(saves=1, failed=3)}).status_code == 422
    ok(post(reviewer, path, body))
    result = ok(post(reviewer, base + "/reviews", dict(revision=rev, ids=ids, decision="APPROVED")))
    ok(post(reviewer, base + "/finalize", dict(revision=result["revision"])))
    ok(
        post(
            reviewer,
            path,
            {
                **body,
                "sequence": 3,
                "totals": dict(
                    actions=8,
                    saves=2,
                    failed=1,
                    details=3,
                    reopens=1,
                    searches=2,
                    empty=1,
                    started=1,
                    completed=1,
                    active_ms=12300,
                    focus=1,
                    shortcuts=2,
                ),
            },
        )
    )
    ok(post(reviewer, path, body))
    with SessionLocal.begin() as db:
        assert len(db.scalars(select(ReviewVisit)).all()) == 1
        db.add(
            Job(
                kind="import",
                user_id="test",
                warehouse=batch["warehouse"],
                state="FAILED",
                payload={},
                error="Excel 文件损坏 private",
            )
        )
        db.add(
            Job(
                kind="import",
                user_id="test",
                warehouse=batch["warehouse"],
                state="DONE",
                payload={},
                result={"issues": [{"row": 2, "message": "物料未维护 private"}]},
            )
        )
    experience = lens(admin, "experience")
    assert "private" not in str(experience)
    assert experience["imports"]["blocked"] == 2
    totals = experience["total"]
    assert totals["complete"]["lines"] == n and totals["usage"]["actions"] == 8
    assert totals["usage"]["keyboard"] == totals["usage"]["focused"] == 1
    assert lens(admin, "versions")["groups"][0]["key"] == "73"
    assert report(admin, "combined", "team", efficiency=True)["efficiency"]["times"]["final"]["n"] == 1
    ok(post(reviewer, path, {**body, "build": 74}))
    assert lens(admin, "versions")["mixed"] == 1 and not lens(admin, "versions")["groups"]


def test_split_resubmit_and_observations(clients):
    planner, reviewer, admin, _ = clients
    b, v, base, rev, ids = begin(clients)
    a = ok(
        post(
            reviewer,
            base + "/reviews",
            dict(
                revision=rev,
                ids=ids[:1],
                decision="APPROVED",
                interaction={"mode": "detail", "active_ms": 1450},
            ),
        )
    )
    d = ok(
        post(
            reviewer,
            base + "/reviews",
            dict(revision=a["revision"], ids=ids[1:], decision="REJECTED", reason="库存充足"),
        )
    )
    split = ok(post(reviewer, base + "/return", dict(revision=d["revision"], mode="release_approved")))
    assert lens(admin, "materials")["hard"][0]["active"]["mean"] == 1.45
    before = lens(admin, "collaboration")["total"]
    assert before["early"] == 1 and before["lead"]["n"] == 0 and before["first"] == 1
    next_base = "/versions/" + split["version_id"]
    ok(post(planner, next_base + "/submit", dict(revision=ok(planner.get(P + next_base))["revision"])))
    r = claim(reviewer, next_base)
    a = ok(
        post(
            reviewer, next_base + "/reviews", dict(revision=r["revision"], ids=ids[1:], decision="APPROVED")
        )
    )
    ok(post(reviewer, next_base + "/finalize", dict(revision=a["revision"])))
    after = lens(admin, "collaboration")["total"]
    assert after["resolved"] == after["complete"] == after["roundsBack"] == after["lead"]["n"] == 1
    assert after["unchanged"] == after["paired"] == after["notes"] == len(ids) - 1
    assert after["reasons"] == [["库存充足", len(ids) - 1]]
    assert lens(admin, "rules", dimension="signals")["total"]["rechecked"] == len(ids) - 1
    today = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        db.get(Version, v["id"]).finalized_at = (today - timedelta(days=10)).isoformat()
    obs = lens(admin, "outcomes", dimension="decision")
    assert obs["total"]["lines"] == len(ids) and not obs["total"]["observed"]
    from io import BytesIO
    from openpyxl import load_workbook

    response = admin.get(
        P + "/work-records", params=dict(role="combined", scope="team", analysis="outcomes", template="zh")
    )
    sheet = load_workbook(BytesIO(response.content))
    values = list(sheet.active.values)
    index = next(i for i, row in enumerate(values, 1) if row[1] == 1)
    entry = dict(zip(("number", "seq", "warehouse", "code", "name", "release"), values[index - 1]))
    row = {k: entry[k] for k in ("number", "seq", "warehouse", "code")}
    row.update(
        start=(today.date() - timedelta(days=4)).isoformat(),
        end=today.date().isoformat(),
        sales=8,
        stock=1,
        demand=10,
        filled=9,
    )
    path = "/work-records/observations"
    assert post(planner, path, dict(rows=[row])).status_code == 403
    for other in (
        dict(filled=12),
        dict(sales=-1),
        dict(code="wrong"),
        dict(start=entry["release"]),
        dict(warehouse="other"),
    ):
        assert post(admin, path, dict(rows=[{**row, **other}])).status_code in (403, 422)
    assert post(admin, path, dict(rows=[row, row])).status_code == 422
    with SessionLocal() as db:
        assert not db.scalar(select(ReleaseObservation))
    for col, k in enumerate(("start", "end", "sales", "stock", "demand", "filled"), 7):
        sheet.active.cell(index, col).value = row[k]
    stream = BytesIO()
    sheet.save(stream)
    assert (
        ok(admin.post(P + path + "/file", files={"file": ("observe.xlsx", stream.getvalue())}))["changed"]
        == 1
    )
    assert ok(post(admin, path, dict(rows=[row])))["changed"] == 0
    assert post(admin, path, dict(rows=[{**row, "sales": 7}])).status_code == 409
    ok(post(admin, path, dict(rows=[{**row, "sales": 7}], replace=True)))
    out = lens(admin, "outcomes")["total"]
    assert (out["sales"], out["observed"], out["filled"], out["demand"]) == (7, 1, 9, 10)


def test_intervention_denominators_and_return_matching():
    from types import SimpleNamespace as Item
    from backend.work_analysis import issues

    def row(**changes):
        data = dict(
            qty=(5, 0),
            initial=((10, 0), 5, True),
            status="EXCEPTION_APPROVED",
            edits=1,
            returned=False,
            released=True,
            signals=["ABOVE"],
            active=1.2,
            missing=None,
            state="APPROVED",
            trial=None,
            next=None,
        )
        return Item(**{**data, **changes})

    observed = issues(
        [
            row(missing=True),
            row(qty=(6, 0), edits=2, missing=False),
            row(
                qty=(10, 0),
                status="REJECTED",
                returned=True,
                released=False,
                state="RETURNED",
                trial=3,
                next=row(state="RETURNED", qty=(3, 0), returned=True),
            ),
            row(qty=(10, 0), initial=((10, 0), 10, False), signals=["clear"]),
            row(qty=(5, 0), initial=None, status="", edits=0, state="IN_REVIEW", released=False),
        ]
    )
    assert (observed["suggestions"], observed["adopted"], observed["adjusted"]) == (3, 1, 1)
    assert (observed["alertDecisions"], observed["direct"], observed["alerted"], observed["changed"]) == (
        3,
        1,
        3,
        2,
    )
    assert observed["missing"] == 1 and observed["covered"] == 2
    assert observed["trialPairs"] == observed["trialAdopted"] == 1
    uptake = issues([
        row(returned=True, trial=(None, 0), next=row(qty=(7, 0))),
        row(returned=True, trial=(5, 2), next=row(qty=(5, 1))),
        row(returned=True, trial=(5, 2), next=row(qty=(5, 2))),
        row(returned=True, trial=(5, 0), next=row(qty=(5, None))),
    ])
    assert (uptake["trialPairs"], uptake["trialAdopted"]) == (3, 2)
    assert observed["repeated"] == observed["rechecked"] == 1


def test_auto_close_has_no_final_wait_or_partial_visit_average(clients):
    planner, reviewer, admin, _ = clients
    b, v, base, rev, ids = begin(clients)
    with SessionLocal.begin() as db:
        ver = db.get(Version, v["id"])
        from copy import deepcopy

        rows = deepcopy(ver.items)
        at = datetime.now(timezone.utc).isoformat()
        for r in rows:
            r["decision"] = dict(status="APPROVED", batch=True, reviewer_id=ver.reviewer_id, reviewed_at=at)
        ver.items, ver.state, ver.finalized_at = rows, "APPROVED", at
        db.add(
            ReviewVisit(
                id="test",
                version_id=ver.id,
                day=datetime.now(timezone.utc).date(),
                build=73,
                sequence=1,
                totals=dict(active_ms=4000, actions=2, completed=1),
            )
        )
    assert report(admin, "combined", "team", efficiency=True)["efficiency"]["times"]["final"]["n"] == 0
    assert not lens(admin, "versions")["groups"][0]["complete"]
