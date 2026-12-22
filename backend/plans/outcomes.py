"""Close a review round by final decision, split release or return for revision."""

from collections import Counter
from copy import deepcopy

from fastapi import HTTPException
from sqlalchemy import select

from .. import orders, releases
from ..db import User, Version, audit, now, uid
from ..exceptions import approval_status, confirmation, demand, warning_record
from ..ledger_query import status_groups
from ..return_feedback import next_feedback, project_rows
from ..review_recipients import (
    result_audience,
)
from .access import review_access
from .notifications import workflow_notice
from .quantities import declaration_errors


def check_release(db, batch, rows):
    """Old submissions may predate draft validation. Only check amounts entering orders."""
    releases.ensure_new_materials(db, batch, (r["input"]["material_code"] for r in rows))
    for row in rows:
        if releases.status(row) in releases.REJECTED:
            continue
        item = row["input"]
        errors = declaration_errors(item)
        if errors:
            raise HTTPException(422, f"{item['material_code']} {errors[0]['message']}，请将该行退回修改")


def finalize(db, user, version_id, data):
    batch, ver = review_access(db, user, version_id, data.get("revision"))
    previous_rows = ver.items
    demand(bool(ver.items), "空白计划不能终审")
    outcome = data.get("outcome", "APPROVED")
    demand(outcome in ("APPROVED", "REJECTED"), "请选择有效的整单终审结果")
    report = confirmation(ver.items, "finalize", ver.revision)
    if outcome == "REJECTED":
        demand(report["approval_blocked"], "当前没有不批准的物料，不能整单不批准")
    else:
        demand(not report["approval_blocked"], "存在不批准的物料，请退回计划，或选择整单不批准")
        check_release(db, batch, ver.items)
    at = now()
    record = warning_record(data, report, user, at)
    completed_ids = []
    if outcome == "APPROVED" and report["unreviewed"]:
        rows = deepcopy(ver.items)
        for row in rows:
            if not row.get("decision"):
                completed_ids.append(row["id"])
                row["decision"] = {
                    "status": approval_status(row["result"]),
                    "batch": True,
                    "reviewer_id": user.id,
                    "reviewer_name": user.name,
                    "reviewed_at": at,
                    "reason": record["reason"],
                    "ack_flags": [],
                    "air_confirmed": False,
                }
        ver.items = rows
    approved = report["total"] if outcome == "APPROVED" else 0
    message = f"已通过终审，核准 {approved} 行" if approved else f"已整单不批准，{report['total']} 行均不执行"
    ver.state = batch.state = outcome
    ver.finalized_at = at
    if approved:
        orders.start_round(db, ver)
    batch.updated_at = at
    audit(
        db,
        user,
        "完成终审",
        batch.warehouse,
        batch.id,
        ver.id,
        outcome=outcome,
        rows=report["total"],
        material_before=previous_rows,
        material_after=ver.items,
        include_unchanged=True,
        rejected=report["total"] - approved,
        approved=approved,
        exception_approved=report["exception_approved"],
        reviewed_approved=report["reviewed_approved"],
        reviewed_exception=report["reviewed_exception"],
        reviewed_rejected=report["rejected"],
        unreviewed=report["unreviewed"],
        batch_approved=report["unreviewed"] if approved else 0,
        warning_rows=report["affected_count"],
        issue_hash=report["issue_hash"],
        reason=record["reason"],
        actor_name=user.name,
        line_statuses=status_groups(ver.items, completed_ids),
    )
    workflow_notice(
        db,
        batch,
        ver,
        user,
        outcome,
        batch.title + " " + message,
        result_audience(db, batch, ver, final=True),
        approved_count=approved,
        rejected_count=report["total"] - approved,
        reason=record["reason"],
    )
    db.flush()
    return {"state": outcome, "revision": ver.revision}


def return_batch(db, user, version_id, data):
    batch, old = review_access(db, user, version_id, data.get("revision"))
    reason = str(data.get("reason") or "").strip()
    demand(len(reason) <= 2000, "退回备注最多2000字")
    requested = data.get("ids", [])
    demand(isinstance(requested, list) and all(isinstance(i, str) for i in requested), "请选择本版本物料")
    requested = set(requested)
    demand(requested <= {row["id"] for row in old.items}, "所选物料不属于本版本")
    mode = data.get("mode", "return")
    demand(mode in ("return", "release_approved"), "无效的退回方式")
    split = mode == "release_approved"
    decisions = Counter(releases.status(r) for r in old.items)
    approved = sum(decisions[k] for k in releases.APPROVED)
    rejected = sum(decisions[k] for k in releases.REJECTED)
    complete = approved + rejected == len(old.items)
    if complete and approved and rejected and not split:
        raise HTTPException(409, "本版已全部复审，请刷新后确认“放行并退回”")
    released_count = approved if split else 0
    if split:
        demand(complete, "请先审完本版所有行，再放行并退回")
        demand(approved and rejected, "放行并退回需要同时存在已批准和不批准的行")
        demand(not requested, "系统按逐行决定分配放行和退回物料")
        check_release(db, batch, old.items)
        old.state = releases.SPLIT
        old.finalized_at = now()
        orders.start_round(db, old)
        rows = deepcopy([r for r in old.items if releases.status(r) in releases.REJECTED])
    else:
        old.state = "RETURNED"
        rows = deepcopy(old.items)
    from .quantities import next_round, restore_baselines

    restore_baselines(old, rows)
    rows = project_rows(db, old, rows)
    flagged = []
    for row in rows:
        next_round(row, old.seq)
        previous = row.get("decision")
        row.pop("updated_return_trial", None)
        row.pop("return_response", None)
        row["return_feedback"] = next_feedback(row, old.seq)
        # Only an actual rejection may survive a round without line decisions.
        # An explicit legacy request must never reuse a stale quantity suggestion.
        if previous or not row["return_feedback"] or row["id"] in requested:
            row["previous_decision"] = deepcopy(previous)
        row.pop("submission_override", None)
        row.pop("return_requested", None)
        row.pop("return_reason", None)
        rejected = (previous or {}).get("status") in releases.REJECTED
        if rejected or row["id"] in requested:
            # ids is a compatibility hint from older clients. Preserve the frozen review.
            reason_on_line = previous.get("reason") if rejected else None
            row.update(
                decision=None,
                return_requested=True,
                return_reason=reason_on_line or (reason if row["id"] in requested else ""),
            )
            flagged.append(row)
    from .market import return_basis

    rule_id, snapshot_id, rows = return_basis(db, batch, old, rows)
    ver = Version(
        id=uid(),
        batch_id=batch.id,
        seq=old.seq + 1,
        snapshot_id=snapshot_id,
        rule_id=rule_id,
        items=rows,
    )
    db.add(ver)
    db.flush()
    batch.current_id = ver.id
    batch.state = "RETURNED"
    batch.updated_at = now()
    returned_source = (
        [r for r in old.items if releases.status(r) in releases.REJECTED] if split else old.items
    )
    audit(
        db,
        user,
        "退回修改",
        batch.warehouse,
        batch.id,
        old.id,
        reason=reason,
        new_version=ver.id,
        returned_to_name=db.scalar(select(User.name).where(User.id == batch.owner)),
        material_before=returned_source,
        material_after=ver.items,
        include_unchanged=True,
        released_count=released_count,
        ids=[r["id"] for r in flagged],
        material_codes=[r["input"]["material_code"] for r in flagged],
    )
    detail = f"，{len(flagged)} 行需修改" if flagged else ""
    if split:
        released_ids = [r["id"] for r in old.items if releases.status(r) in releases.APPROVED]
        audit(
            db,
            user,
            "放行备料",
            batch.warehouse,
            batch.id,
            old.id,
            actor_name=user.name,
            count=released_count,
            line_statuses=status_groups(old.items, released_ids),
            material_rows=[r for r in old.items if releases.status(r) in releases.APPROVED],
        )
        workflow_notice(
            db,
            batch,
            ver,
            user,
            "RELEASE_RETURN",
            f"{batch.title} 已放行 {released_count} 行备料，{len(flagged)} 行退回修改",
            result_audience(db, batch, old, final=True),
            reviewed_version=old,
            approved_count=released_count,
            flagged_count=len(flagged),
            reason=reason,
        )
    else:
        workflow_notice(
            db,
            batch,
            ver,
            user,
            "RETURNED",
            f"{batch.title} 已整单退回{detail}",
            result_audience(db, batch, old, final=False),
            reviewed_version=old,
            flagged_count=len(flagged),
            reason=reason,
        )
    return {
        "state": "RETURNED",
        "version_id": ver.id,
        "released_count": released_count,
        "returned_count": len(flagged),
    }
