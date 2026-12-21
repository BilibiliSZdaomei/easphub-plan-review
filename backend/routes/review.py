"""Preview checks, apply row edits, and dispatch transitions with idempotent receipts."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from .. import (
    ledger_query,
    plan_undo,
    releases,
    review_recipients,
    review_reminders,
)
from .. import quantity_review as qr
from ..adapters import MAX_ROWS
from ..api_common import context, once
from ..auth import role
from ..db import (
    Rule,
    User,
)
from ..exceptions import approval_status, confirmation, demand
from ..http_compression import PlanReadRoute
from ..plan_table import requested_table, table_receipt
from ..plans import access as plan_access
from ..plans import basis as plan_basis
from ..plans import calculation as plan_calculation
from ..plans import drafts as plan_drafts
from ..plans import outcomes as plan_outcomes
from ..plans import review as plan_review
from ..plans import submission as plan_submission

router = APIRouter()
table_writes = APIRouter(route_class=PlanReadRoute)


@router.post("/versions/{version_id}/nudge")
def nudge(version_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    return once(db, user, request, data, lambda: review_reminders.nudge(db, user, version_id, data),
                on_replay=lambda: plan_access.read_projection(db, user, version_id, rows=False),
                replay_conflicts=True)


@router.post("/versions/{version_id}/issue-preview")
def preview_draft_issues(version_id: str, data: dict, ctx=Depends(context, scope="function")):
    from ..plan_issues import issue_preview

    db, user = ctx
    batch, version = plan_access.read_projection(db, user, version_id, rows=True)
    plan_access.editable(user, batch, version, data.get("revision"))
    return issue_preview(
        version,
        db.get(Rule, version.rule_id),
        data.get("edits", {}),
        data.get("group", "all"),
        data.get("page", 1),
        namespace=db.get_bind(),
    )


@router.get("/versions/{version_id}/confirmation")
def get_confirmation(
    version_id: str, stage: str = "submit", all: bool = False, ctx=Depends(context, scope="function")
):
    db, user = ctx
    batch, ver = plan_access.read_projection(db, user, version_id, rows=True)
    demand(stage in ("submit", "finalize"), "确认阶段无效")
    if stage == "submit":
        plan_access.editable(user, batch, ver, ver.revision)
    else:
        role(user, "REVIEWER")
        demand(user.id != batch.owner, "不能审批自己的计划", 403)
        demand(ver.state in ("SUBMITTED", "IN_REVIEW"), "当前版本不在复审中", 409)
    rows = ver.items
    if stage == "submit":
        rule = db.get(Rule, ver.rule_id)
        from ..v4_sources import prepare_air

        plan_calculation.check_submission_inputs(rows, rule.package)
        prepare_air(rule, (row["input"] for row in rows))
        rows = [
            {**r, "result": plan_calculation.plan_result(r["input"], rule, ver.snapshot_id)} for r in rows
        ]
    report = confirmation(rows, stage, ver.revision, all_rows=all)
    report.update(
        warehouse=batch.warehouse,
        period=batch.period,
        number=batch.number,
        quantities=qr.stage_quantities(db, ver, rows),
        checks=qr.decision_facts(rows),
    )
    if stage == "finalize" and report["rejected"]:
        approved = [r for r in rows if releases.status(r) in releases.APPROVED]
        rejected = [r for r in rows if releases.status(r) in releases.REJECTED]
        report.update(
            approved_quantities=qr.stage_quantities(db, ver, approved),
            approved_checks=qr.decision_facts(approved),
            returned_quantities=qr.stage_quantities(db, ver, rejected),
        )
    if stage == "submit":
        from ..review_recipients import review_pool
        from ..rules import fingerprint

        pool = review_pool(db, batch)
        report["submission_recipients"] = review_recipients.submission_choices(db, batch, ver)
        report["pool_names"] = sorted(db.scalars(select(User.name).where(User.id.in_(pool))))
        report["pool_hash"] = fingerprint(sorted(pool))
    return report


@table_writes.patch("/versions/{version_id}/items")
def edit_rows(version_id: str, data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    view = requested_table(data)
    current = plan_access.version_access(db, user, version_id, reuse_rows=True)
    receipt = plan_drafts.patch_items(db, user, version_id, data, access=current)
    if view is None:
        return receipt
    return JSONResponse(table_receipt(db, user, current, view, receipt))


@router.post("/versions/{version_id}/review-summary")
def review_summary(version_id: str, data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")
    batch, ver = plan_access.read_projection(db, user, version_id, rows=True)
    raw = data.get("ids")
    demand(
        isinstance(raw, list) and 0 < len(raw) <= MAX_ROWS and all(isinstance(i, str) for i in raw),
        "请选择当前版本的记录",
    )
    ids = set(raw)
    selected = [r for r in ver.items if r["id"] in ids]
    demand(len(selected) == len(ids), "请选择当前版本的记录")
    if data.get("decision") == "RESET":
        # Only show codes whose decisions will change, even for cross-page selections.
        reviewed = [r for r in selected if r.get("decision")]
        return {
            "revision": ver.revision,
            **ledger_query.progress(selected),
            "codes": [row["input"]["material_code"] for row in reviewed[:3]],
        }
    rows = [r for r in selected if not r.get("decision")] if data.get("only_pending") is True else selected
    exceptions = sum(approval_status(r["result"]) == "EXCEPTION_APPROVED" for r in rows)
    summary = {
        "flags": sorted({flag for r in rows for flag in r["result"]["manual_flags"]}),
        "exception": bool(exceptions),
        "exception_count": exceptions,
        "count": len(rows),
    }
    if data.get("only_pending") is True:
        summary.update(
            revision=ver.revision,
            checks=qr.decision_facts(rows),
            quantities=qr.quantities(qr.effective_input(r) for r in rows),
            preserved=len(selected) - len(rows),
            preserved_rejected=sum(releases.status(r) in releases.REJECTED for r in selected),
            errors=sum(r["result"]["data_status"] == "ERROR" for r in rows),
            delayed=sum(r["result"].get("delay_replenishment") is True for r in rows),
        )
    return summary


@router.get("/versions/{version_id}/reviewers")
def review_candidates(version_id: str, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")
    batch, ver = plan_access.read_projection(db, user, version_id, rows=False)
    demand(
        ver.state in plan_access.ACTIVE_REVIEW_STATES and batch.current_id == ver.id,
        "当前版本不在复审中",
        409,
    )
    demand(review_recipients.eligible_reviewer(user, batch), "没有本计划的复审权限", 403)
    candidates = db.scalars(select(User).where(User.active.is_(True)).order_by(User.name, User.username))
    return [
        {"id": u.id, "name": u.name, "username": u.username}
        for u in candidates
        if u.id != ver.reviewer_id and review_recipients.eligible_reviewer(u, batch)
    ]


@router.post("/versions/{version_id}/items")
def append_rows(version_id: str, data: dict, ctx=Depends(context, scope="function")):
    return plan_drafts.add_items(*ctx, version_id, data)


@router.delete("/versions/{version_id}/items")
def remove_rows(version_id: str, data: dict, ctx=Depends(context, scope="function")):
    return plan_drafts.delete_items(*ctx, version_id, data)


@router.post("/versions/{version_id}/basis")
def change_basis(version_id: str, data: dict, ctx=Depends(context, scope="function")):
    return plan_basis.switch_basis(*ctx, version_id, data)


@router.post("/versions/{version_id}/snapshot-preview")
def preview_snapshot(version_id: str, data: dict, ctx=Depends(context, scope="function")):
    return plan_basis.preview_basis(*ctx, version_id, data)


def action_route(action):
    def endpoint(version_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
        db, user = ctx

        def perform():
            result = action(db, user, version_id, data)
            if action in (
                plan_submission.submit,
                plan_review.claim,
                plan_review.transfer,
                plan_outcomes.finalize,
                plan_outcomes.return_batch,
            ):
                plan_undo.forget(db, version_id)
            return result

        return once(
            db,
            user,
            request,
            data,
            perform,
            replay_conflicts=action in (plan_undo.undo, plan_undo.redo),
            on_replay=lambda: plan_access.version_access(db, user, version_id, lock=False),
        )

    return endpoint


@table_writes.post("/versions/{version_id}/reviews")
def save_reviews(version_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    view = requested_table(data)
    current = None

    def perform():
        nonlocal current
        current = plan_access.review_access(db, user, version_id, data.get("revision"), decision_edit=True)
        return plan_review.review(db, user, version_id, data, access=current)

    def replay():
        nonlocal current
        current = plan_access.version_access(db, user, version_id, lock=False)

    receipt = once(db, user, request, data, perform, on_replay=replay)
    if view is None:
        return receipt
    # Keep the durable idempotency receipt small. A replay reads the latest authorized projection.
    # The compact table contains JSON primitives. Serialize it once in the
    # request worker, without walking every cell again on the event loop.
    return JSONResponse(table_receipt(db, user, current, view, receipt))


router.include_router(table_writes)


for name, fn in [
    ("undo", plan_undo.undo),
    ("redo", plan_undo.redo),
    ("submit", plan_submission.submit),
    ("claim", plan_review.claim),
    ("transfer", plan_review.transfer),
    ("finalize", plan_outcomes.finalize),
    ("return", plan_outcomes.return_batch),
]:
    router.add_api_route("/versions/{version_id}/" + name, action_route(fn), methods=["POST"])
