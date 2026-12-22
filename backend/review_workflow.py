"""Read-only workflow views. Business actions stay in services and releases."""

from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import defer

from . import plan_visibility, releases, snapshot_scope, v4
from .auth import role, scope
from .comparison import IMPORT_METADATA
from .first_release import add_first_release
from .db import Audit, Batch, Snapshot, Version
from .exceptions import demand
from .governance import effective_input
from .periods import previous_sales_months
from .plans import access as plan_access
from .plans import calculation as plan_calculation
from .quantity_review import unit
from .return_feedback import note, row_key


def elapsed(start, end):
    """Calendar time only. Never turn a missing or ambiguous timestamp into a zero."""
    try:
        a, b = (datetime.fromisoformat(s) for s in (start, end))
        if a.tzinfo and b.tzinfo and a <= b:
            return int((b - a).total_seconds())
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def queue(db, user, rows):
    if not rows:
        return rows
    add_first_release(db, rows)
    active = select(Batch.current_id).where(
        plan_visibility.visible_batch_filter(db, user), Batch.state == "IN_REVIEW"
    )
    claims = dict(
        db.execute(
            select(Audit.version_id, func.min(Audit.created_at))
            .where(Audit.version_id.in_(active), Audit.action == "领取复审")
            .group_by(Audit.version_id)
        ).all()
    )
    split = set(
        db.scalars(
            select(Version.batch_id)
            .join(Batch, Version.batch_id == Batch.id)
            .where(Version.state == releases.SPLIT, plan_visibility.visible_batch_filter(db, user))
            .distinct()
        )
    )
    at = datetime.now(timezone.utc).isoformat()
    for b in rows:
        state = b["state"]
        since = b.pop("_created")
        submitted = b.pop("_submitted")
        if state == "SUBMITTED":
            since = submitted
        elif state == "IN_REVIEW":
            since = claims.get(b["current_id"]) if b["reviewer_id"] else None
        elif state not in ("DRAFT", "RETURNED"):
            since = None
        counts = b["summary"]
        complete = counts["total"] > 0 and counts["total"] == counts.get("review_approved", 0) + counts.get(
            "review_exception", 0
        )
        b.update(
            stage_seconds=elapsed(since, at),
            has_release=b["id"] in split or (state == "APPROVED" and complete),
            queue_seconds=elapsed(submitted, claims.get(b["current_id"])) if state == "IN_REVIEW" else None,
        )
    return rows


def creation(db, user, warehouse, period, snapshot_id):
    role(user, "PLANNER")
    scope(user, warehouse)
    months = previous_sales_months(period)
    rule = plan_calculation.active_rule(db, warehouse)
    snap = db.get(Snapshot, snapshot_id, options=[defer(Snapshot.items)]) if snapshot_id else None
    if snapshot_id:
        demand(snapshot_scope.applicable(db, snap, warehouse), "请选择本仓有效数据快照")
    existing = list(
        db.scalars(
            select(Batch.number)
            .where(
                Batch.warehouse == warehouse,
                Batch.period == period,
                plan_visibility.visible_batch_filter(db, user),
            )
            .order_by(Batch.updated_at.desc())
        )
    )
    return dict(
        warehouse=warehouse,
        period=period,
        months=months,
        rule=rule.name,
        rule_id=rule.id,
        scope=rule.scope,
        snapshot_date=snap.as_of if snap else None,
        total=len(existing),
        existing=existing[:3],
    )


def responses(previous, version, *, submitted=None):
    old = {row_key(r): r for r in previous.items}
    new = {row_key(r): r for r in (version.items if submitted is None else submitted)}
    skip = IMPORT_METADATA | {
        "source_update",
        "trial_sea_qty",
        "trial_air_qty",
        "source_schema",
        "material_code",
        "month_labels",
    }
    qty = {"sea_plan_qty", "air_plan_qty"}
    notes = {"reason", "reason_code", "air_reason"}
    for key in dict.fromkeys([*new, *old]):
        a, b = old.get(key), new.get(key)
        code = (b or a)["input"]["material_code"]
        before = effective_input(a) if a else {}
        after = effective_input(b) if b else {}

        def changed(k):
            x, y = before.get(k), after.get(k)
            if k not in notes and v4.amount(x) is not None:
                return v4.amount(x) != v4.amount(y)
            return x != y and not (x in ("", None) and y in ("", None))

        fields = {k for k in (before.keys() | after.keys()) - skip if changed(k)} if a and b else set()
        if a and b:
            # A DMS or standard lookup can change without any worksheet cell changing.
            for field in ("air_allowed", "v4_basis"):
                if a["result"].get(field) != b["result"].get(field):
                    fields.add(field)
        returned = bool((b or {}).get("return_requested")) or (a and releases.status(a) in releases.REJECTED)
        if not b:
            kind = (
                "released"
                if previous.state == releases.SPLIT and releases.status(a) in releases.APPROVED
                else "removed"
            )
        elif not a:
            kind = "added"
        elif fields & qty:
            kind = "quantity"
        elif fields - notes:
            kind = "basis"
        elif fields & notes:
            kind = "note"
        else:
            kind = "unanswered" if returned else "same"
        old_decision = (a or {}).get("decision") or {}
        # Never use the new review as feedback on an earlier submission.
        history = (b or {}).get("return_feedback") if a else None
        decision_note = note(old_decision)
        reason = decision_note or (b or {}).get("return_reason")
        origin = old_decision if decision_note else {}
        source_seq = getattr(previous, "seq", None) if reason else None
        if not reason and history:
            reason = note(history)
            origin = history
            source_seq = history["seq"]
        yield dict(
            code=code,
            id=b["id"] if b else None,
            kind=kind,
            returned=bool(returned),
            carried=bool(b and old_decision and b.get("decision") == old_decision),
            decided=bool(b and b.get("decision")),
            changed=sorted(fields),
            before=[before.get("sea_plan_qty"), before.get("air_plan_qty")],
            unit=unit(after or before),
            trial=v4.recorded_adjustments(a)[0] if a else None,
            trial_air=v4.recorded_adjustments(a)[1] if a else None,
            old_unit=unit(before or after),
            reason=reason,
            feedback=bool(history),
            source_seq=source_seq,
            source_reviewer=origin.get("reviewer_name"),
            after=[after.get("sea_plan_qty"), after.get("air_plan_qty")],
            note=after.get("reason") or after.get("air_reason"),
            status=b["result"].get("quantity_status") if b else None,
        )


def comparison(db, user, version_id, revision):
    batch, ver = plan_access.version_access(db, user, version_id, lock=False, reuse_rows=True)
    demand(ver.revision == revision, "计划已更新，请刷新", 409)
    prev = db.scalar(select(Version).where(Version.batch_id == batch.id, Version.seq == ver.seq - 1))
    demand(prev is not None, "未找到上一版", 404)
    items = list(responses(prev, ver))
    return dict(
        revision=revision,
        seq=prev.seq,
        split=prev.state == releases.SPLIT,
        counts=Counter(i["kind"] for i in items),
        carried=sum(i["carried"] for i in items),
        pending=sum(bool(i["id"]) and not i["decided"] for i in items),
        items=items,
    )


def handoff(rows):
    last = max(
        (r for r in rows if (r.get("decision") or {}).get("reviewed_at")),
        key=lambda r: r["decision"]["reviewed_at"],
        default=None,
    )
    counts = Counter(releases.status(r) for r in rows)
    return dict(
        total=len(rows),
        pending=counts[None],
        rejected=sum(counts[k] for k in releases.REJECTED),
        exceptions=counts["EXCEPTION_APPROVED"],
        last_code=last["input"]["material_code"] if last else None,
        last_reviewer=last["decision"].get("reviewer_name") if last else None,
    )
