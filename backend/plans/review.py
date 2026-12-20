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


def _adjustment(raw, mode):
    if raw in (None, ""):
        return None
    try:
        quantity = number(raw)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    demand(quantity is not None and quantity >= 0 and "%" not in str(raw), f"调整后{mode}量须为非负数")
    return serial(quantity)


def preview_adjustments(row, rule, raw_sea, raw_air):
    from ..governance import effective_input

    demand(v4.is_v4(rule.package), "调整后试算仅适用于 V4")
    sea = _adjustment(raw_sea, "海运")
    air = _adjustment(raw_air, "空运")
    item = effective_input(row)
    advice = v4.adjusted_advice(item, row["result"], sea, rule.package["params"], air)
    return sea, air, advice, serial(v4.order_total(item, sea, air))


def trial_quantity(row, rule, raw):
    sea, _, advice, _ = preview_adjustments(row, rule, raw, None)
    return sea, advice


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
    raw = data.get("ids")
    demand(isinstance(raw, list) and raw and all(isinstance(i, str) for i in raw), "请选择复审记录")
    ids = set(raw)
    demand(ids <= {r["id"] for r in ver.items}, "所选记录不属于当前版本")
    action = data.get("decision", "APPROVED")
    reset = action == "RESET"
    demand(reset or action in ("APPROVED", "EXCEPTION_APPROVED", "REJECTED", "RETURNED"), "无效审批动作")
    adjusting = "adjusted_plan" in data or "adjusted_air" in data
    if reset:
        demand(not data.get("only_pending") and not adjusting, "取消复审只能用于已审行")
    reason = str(data.get("reason") or "").strip()
    demand(len(reason) <= 2000, "复审备注最多2000字")
    approve = action in ("APPROVED", "EXCEPTION_APPROVED")
    trial_rule = None
    if adjusting:
        demand(len(ids) == 1, "请逐行调整海运或空运数量")
        trial_rule = db.get(Rule, ver.rule_id)
    flags_input = data.get("ack_flags", [])
    demand(isinstance(flags_input, list) and all(isinstance(f, str) for f in flags_input), "关注项格式无效")
    ack = set(flags_input)
    from ..air_review import enforce, restriction
    air_verified = data.get("air_confirmed") is True
    reason_code = canonical_reason(data.get("reason_code"))
    demand(
        not reason_code or (isinstance(reason_code, str) and reason_code in REASON_LABELS),
        "无效的复审原因类别",
    )
    only_pending = len(ids) > 1 or data.get("only_pending") is True
    rows = list(ver.items)
    positions = []
    preserved = 0
    exceptions = 0
    reviewed_at = now()
    for index, row in enumerate(rows):
        if row["id"] not in ids:
            continue
        if reset:
            if row.get("decision"):
                rows[index] = {**row, "decision": None}
                positions.append(index)
            else:
                preserved += 1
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
            "air_confirmed": air_verified and ("AIR" in flags or restriction(row) == "无数据"),
        }
        if approve:
            enforce(row, decision, single=not only_pending)
        previous = {k: v for k, v in (row.get("decision") or {}).items() if k != "reviewed_at"}
        if trial_rule:
            prior_sea, prior_air = v4.recorded_adjustments(row)
            sea, air, advice, _ = preview_adjustments(
                row, trial_rule, data.get("adjusted_plan", prior_sea), data.get("adjusted_air", prior_air)
            )
            # Explicit nulls clear imported and returned suggestions, including zero.
            decision.update(adjusted_plan=sea, adjusted_air=air, adjusted_advice=advice)
        elif "adjusted_plan" in previous or "adjusted_air" in previous:
            decision.update({key: previous[key] for key in ("adjusted_plan", "adjusted_air", "adjusted_advice")
                             if key in previous})
        if previous == decision:
            preserved += 1
            continue
        exceptions += outcome == "EXCEPTION_APPROVED"
        rows[index] = {**row, "decision": {**decision, "reviewed_at": reviewed_at}}
        positions.append(index)
    if positions:
        after_changes = [rows[i] for i in positions]
        processed = [row["id"] for row in after_changes]
        details = {} if reset else dict(
            decision="APPROVED" if approve else "REJECTED",
            exception_approved=exceptions,
            reason=reason,
            reason_code=reason_code,
            interaction=review_interaction(data, len(ids)),
        )
        batch.state = "IN_REVIEW"
        batch.updated_at = now()
        audit(
            db,
            user,
            "取消复审" if reset else "保存行复审",
            batch.warehouse,
            batch.id,
            ver.id,
            ids=processed,
            count=len(processed),
            material_before=[undo_before.rows[i] for i in positions],
            material_after=after_changes,
            actor_name=user.name,
            line_statuses=status_groups(after_changes, processed),
            **details,
        )
        _store_row_updates(db, ver, rows, positions, decisions=True)
        db.flush()
        plan_undo.record(db, user, ver, undo_before, "取消复审" if reset else "复审决定")
        stage_review_rows(db, ver, undo_before.revision, undo_before.rows, positions)
    return {
        "count": len(positions),
        "exception_count": exceptions,
        "preserved": preserved,
        "skipped": [],
        "revision": ver.revision,
        "summary": version_counts(ver),
    }
