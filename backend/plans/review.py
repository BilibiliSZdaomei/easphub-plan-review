"""Claim, hand off and record decisions on a submitted plan."""

from fastapi import HTTPException
from sqlalchemy import select

from .. import plan_undo, v4
from ..db import Rule, User, audit, now
from ..exceptions import approval_status, demand
from ..ledger_query import capture_handoff, status_groups
from ..review_recipients import (
    claim_audience,
    eligible_reviewer,
)
from ..rules import (
    REASON_LABELS,
    canonical_reason,
    number,
    serial,
)
from ..version_rows import stage_review_rows
from .access import assignment, review_access
from .counts import version_counts
from .notifications import workflow_notice
from .row_store import _store_row_updates


def claim(db, user, version_id, data):
    batch, ver = review_access(db, user, version_id, data.get("revision"), require_claim=False)
    demand(not assignment(db, batch, ver)["reviewer_id"], "计划已被领取，请刷新", 409)
    old = ver.reviewer_id
    ver.reviewer_id = user.id
    ver.reviewer_name = user.name
    ver.state = batch.state = "IN_REVIEW"
    batch.updated_at = now()
    workflow_notice(
        db,
        batch,
        ver,
        user,
        "CLAIMED",
        f"{user.name} 已领取「{batch.title}」的复审",
        claim_audience(db, batch, ver, user),
    )
    audit(
        db,
        user,
        "领取复审",
        batch.warehouse,
        batch.id,
        ver.id,
        previous_reviewer_id=old,
        reviewer_id=user.id,
        reviewer_name=user.name,
        material_rows=ver.items,
    )
    db.flush()
    return {"revision": ver.revision, "reviewer_id": user.id, "reviewer_name": user.name}


def transfer(db, user, version_id, data):
    batch, ver = review_access(db, user, version_id, data.get("revision"))
    target_id = data.get("reviewer_id")
    demand(isinstance(target_id, str) and target_id != user.id, "请选择其他复审人员")
    target = db.scalar(select(User).where(User.id == target_id).with_for_update())
    demand(eligible_reviewer(target, batch), "请选择本仓有效复审人员，且不能转给计划创建人")
    ver.reviewer_id = target.id
    ver.reviewer_name = target.name
    batch.updated_at = now()
    audit(
        db,
        user,
        "转交复审",
        batch.warehouse,
        batch.id,
        ver.id,
        from_reviewer_id=user.id,
        from_reviewer_name=user.name,
        reviewer_id=target.id,
        reviewer_name=target.name,
        material_rows=ver.items,
        **capture_handoff(ver.items),
    )
    workflow_notice(
        db,
        batch,
        ver,
        user,
        "TRANSFERRED",
        f"{user.name} 将「{batch.title}」转交给你复审",
        {target.id: "reviewer"},
    )
    db.flush()
    return {"revision": ver.revision, "reviewer_id": target.id, "reviewer_name": target.name}


def trial_quantity(row, rule, raw):
    demand(v4.is_v4(rule.package), "调整后试算仅适用于 V4")
    try:
        quantity = number(raw)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    demand(raw in (None, "") or quantity is not None and quantity >= 0, "调整后海运量须为非负数")
    value = serial(quantity)
    from ..governance import effective_input

    return value, v4.adjusted_advice(effective_input(row), row["result"], value, rule.package["params"])


def review_interaction(data, selected):
    """Only a single detail decision can carry foreground and item request durations."""
    raw = data.get("interaction")
    if not isinstance(raw, dict):
        return {}
    if selected > 1 or raw.get("mode") == "bulk":
        return {"mode": "bulk"}
    if raw.get("mode") == "quick":
        return {"mode": "quick"}
    if raw.get("mode") != "detail":
        return {}
    return {
        "mode": "detail",
        **{k: raw[k] for k in ("active_ms", "load_ms") if type(raw.get(k)) is int and 0 < raw[k] <= 86400000},
    }


def review(db, user, version_id, data, *, access=None):
    batch, ver = access or review_access(db, user, version_id, data.get("revision"), decision_edit=True)
    undo_before = plan_undo.capture(ver)
    ids = set(data.get("ids", []))
    demand(ids, "请选择复审记录")
    demand(ids <= {r["id"] for r in ver.items}, "所选记录不属于当前版本")
    action = data.get("decision", "APPROVED")
    demand(action in ("APPROVED", "EXCEPTION_APPROVED", "REJECTED", "RETURNED"), "无效审批动作")
    reason = str(data.get("reason") or "").strip()
    demand(len(reason) <= 2000, "复审备注最多2000字")
    approve = action in ("APPROVED", "EXCEPTION_APPROVED")
    trial_rule = None
    if "adjusted_plan" in data:
        demand(len(ids) == 1, "请逐行试算调整后海运量")
        trial_rule = db.get(Rule, ver.rule_id)
    flags_input = data.get("ack_flags", [])
    demand(isinstance(flags_input, list) and all(isinstance(f, str) for f in flags_input), "关注项格式无效")
    ack = set(flags_input)
    air = data.get("air_confirmed") is True
    reason_code = canonical_reason(data.get("reason_code"))
    demand(
        not reason_code or (isinstance(reason_code, str) and reason_code in REASON_LABELS),
        "无效的复审原因类别",
    )
    only_pending = len(ids) > 1 or data.get("only_pending") is True
    rows = list(ver.items)
    processed = []
    positions = []
    before_changes = []
    after_changes = []
    preserved = 0
    exceptions = 0
    reviewed_at = now()
    for index, row in enumerate(rows):
        if row["id"] not in ids:
            continue
        if only_pending and row.get("decision"):
            preserved += 1
            continue
        flags = set(row["result"]["manual_flags"])
        outcome = approval_status(row["result"]) if approve else "REJECTED"
        decision = {
            "status": outcome,
            "reason": reason,
            "reason_code": reason_code,
            "reviewer_id": user.id,
            "reviewer_name": user.name,
            "ack_flags": sorted((flags - {"AIR"}) & ack),
            "air_confirmed": "AIR" in flags and air,
        }
        previous = {k: v for k, v in (row.get("decision") or {}).items() if k != "reviewed_at"}
        if trial_rule:
            value, advice = trial_quantity(row, trial_rule, data["adjusted_plan"])
            if value is not None or row["input"].get("trial_sea_qty") not in (None, ""):
                decision.update(adjusted_plan=value, adjusted_advice=advice)
        elif "adjusted_plan" in previous:
            decision.update(
                adjusted_plan=previous["adjusted_plan"], adjusted_advice=previous.get("adjusted_advice")
            )
        if previous == decision:
            preserved += 1
            continue
        exceptions += outcome == "EXCEPTION_APPROVED"
        before_changes.append(row)
        rows[index] = {**row, "decision": {**decision, "reviewed_at": reviewed_at}}
        after_changes.append(rows[index])
        processed.append(row["id"])
        positions.append(index)
    if processed:
        batch.state = "IN_REVIEW"
        batch.updated_at = now()
        audit(
            db,
            user,
            "保存行复审",
            batch.warehouse,
            batch.id,
            ver.id,
            ids=processed,
            count=len(processed),
            material_before=before_changes,
            material_after=after_changes,
            decision="APPROVED" if approve else "REJECTED",
            exception_approved=exceptions,
            reason=reason,
            reason_code=reason_code,
            actor_name=user.name,
            line_statuses=status_groups(after_changes, processed),
            interaction=review_interaction(data, len(ids)),
        )
        _store_row_updates(db, ver, rows, positions, decisions=True)
        db.flush()
        plan_undo.record(db, user, ver, undo_before, "复审决定")
        stage_review_rows(db, ver, undo_before.revision, undo_before.rows, positions)
    return {
        "count": len(processed),
        "exception_count": exceptions,
        "preserved": preserved,
        "skipped": [],
        "revision": ver.revision,
        "summary": version_counts(ver),
    }
