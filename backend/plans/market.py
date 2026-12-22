"""Correct one misclassified plan. Never reissue a submitted decision or an order."""
import re
from copy import deepcopy

from sqlalchemy import select, update
from sqlalchemy.orm import defer

from .. import orders, plan_undo, plan_visibility, releases, snapshot_scope, v4_sources
from ..db import (Audit, Batch, NotificationEvent, PlanRedo, PlanUndo, Rule, Snapshot, User, Version, Warehouse,
                  WorkflowMail, audit, now)
from ..exceptions import demand
from ..markets import MARKET_NAMES, market_key, ordered_warehouses
from ..models import OrderRound
from ..review_recipients import eligible_reviewer, review_pool
from ..roles import has_role
from ..rules import fingerprint
from .access import ACTIVE_REVIEW_STATES, reopen_legacy_rejections
from .calculation import active_rule, material_index, plan_input, plan_result
from .counts import summary, version_counts
from .notifications import notify
from .names import can_rename

CHANGED = "计划、负责人或下单进度已变化，请刷新后重新核对"
MOVED = "更正计划国家"


def label(warehouse):
    return MARKET_NAMES.get(market_key(warehouse.market), warehouse.market)


def location(warehouse):
    return {"code": warehouse.code, "name": warehouse.name, "market": label(warehouse)}


def can_correct(user, batch, version, split):
    return can_rename(user, batch, version) and (has_role(user, "ADMIN") or not split)


def current(db, user, batch_id, current_id, revision, lock=False):
    demand(isinstance(current_id, str) and type(revision) is int, CHANGED, 409)
    stmt = select(Version).options(defer(Version.items)).where(
        Version.batch_id == batch_id, Version.id == current_id)
    version = db.scalar(stmt.with_for_update() if lock else stmt)
    batch = db.get(Batch, batch_id, with_for_update=lock)
    demand(batch and batch.state != plan_visibility.TRASHED, "计划不存在或已移入回收站", 404)
    if not has_role(user, "ADMIN"):
        demand(batch.owner == user.id and batch.warehouse in user.warehouses, "没有该计划的访问权限", 403)
    demand(version and batch.current_id == version.id and revision == version.revision, CHANGED, 409)
    split = version.seq > 1 and db.scalar(select(Version.id).where(
        Version.batch_id == batch.id, Version.state == releases.SPLIT).limit(1)) is not None
    demand(can_correct(user, batch, version, split), "已提交或已有放行记录的计划请由管理员更正国家", 403)
    return batch, version


def is_draft(batch, version):
    return batch.state in ("DRAFT", "RETURNED") and version.state == "DRAFT"


def can_own(person, warehouse):
    return person and person.active and has_role(person, "PLANNER") and warehouse in person.warehouses


def options(db, user, batch_id, current_id, revision):
    batch, version = current(db, user, batch_id, current_id, revision)
    admin = has_role(user, "ADMIN")
    origin = db.get(Warehouse, batch.warehouse)
    owner = db.get(User, batch.owner)
    places = [w for w in ordered_warehouses(db.scalars(select(Warehouse)).all())
              if w.code != origin.code and (admin or w.code in user.warehouses)]
    personnel = []
    if admin and any(not can_own(owner, w.code) for w in places):
        candidates = db.scalars(select(User).where(User.active.is_(True)).order_by(User.name, User.id))
        personnel = [p for p in candidates if has_role(p, "PLANNER") and not db.scalar(
            select(Batch.id).where(Batch.id == batch.id, plan_visibility.review_involvement(db, p.id)))]
    source = db.get(Snapshot, version.snapshot_id, options=[defer(Snapshot.items)]) if (
        is_draft(batch, version) and version.snapshot_id) else None
    result = []
    for w in places:
        transfer = not can_own(owner, w.code)
        replace = bool(source and not snapshot_scope.applicable(db, source, w.code))
        snapshots = []
        if replace:
            query = select(Snapshot.id, Snapshot.name, Snapshot.as_of).where(
                Snapshot.warehouse == w.code).order_by(Snapshot.as_of.desc(), Snapshot.created_at.desc())
            snapshots = [dict(row) for row in db.execute(query).mappings()]
        result.append({**location(w), "transfer": transfer, "replace_snapshot": replace,
                       "snapshots": snapshots, "owners": [
                           {"id": p.id, "name": p.name} for p in personnel
                           if transfer and can_own(p, w.code)]})
    return {"source": location(origin), "owner": owner.name, "title": batch.title, "state": batch.state,
            "draft": is_draft(batch, version), "destinations": result}


def corrected_title(title, source, target):
    # Only replace the market slot of the generated type-date-market-person name.
    match = re.fullmatch(r"(.+-[0-9]{8}-)" + re.escape(label(source)) + r"(-.+)", title)
    candidate = match[1] + label(target) + match[2] if match else title
    return candidate if len(candidate) <= 120 else title


def workbook_input(item):
    # Editing a reference field changes reference_origin to "planner" even on a full upload.
    # A stock snapshot cannot be the same import job as a plan or its private catalogue.
    job = (item.get("source") or {}).get("job_id")
    return item.get("reference_origin") == "plan_file" or bool(job and any(
        job == (item.get(key) or {}).get("job_id") for key in ("plan_source", "reference_book")))


def draft_rows(rows, rule, original_snapshot, snapshot):
    """Keep declarations and uploaded workbooks. Do not copy another warehouse's stock."""
    replacing = original_snapshot != (snapshot.id if snapshot else None)
    lookup = material_index(snapshot.items) if replacing and snapshot else None
    prepared = []
    for row in rows:
        old = row["input"]
        if replacing and not workbook_input(old):
            item = plan_input(old, lookup, replace_plan=True)
            item["material_code"] = old["material_code"]
            for key in ("plan_source", "plan_source_formulas", "reference_book"):
                if key in old:
                    item[key] = deepcopy(old[key])
            if old.get("reference_book"):
                v4_sources.carry_plan_references(item, old)
            if not snapshot:
                for key in ("uom", "quantity_step"):
                    if key in old:
                        item[key] = old[key]
        else:
            item = deepcopy(old)
        prepared.append(item)
    v4_sources.prepare_air(rule, prepared)
    updated = []
    for row, item in zip(rows, prepared):
        result = plan_result(item, rule, snapshot.id if snapshot else None)
        line = {**row, "input": item, "result": result, "decision": None}
        line.pop("submission_override", None)
        updated.append(line)
    return updated


def return_basis(db, batch, old, rows):
    """First new draft after an administrative correction must use the destination basis."""
    moved = db.scalar(select(Audit.id).where(
        Audit.batch_id == batch.id, Audit.version_id == old.id, Audit.action == MOVED,
        Audit.detail["state"].as_string().in_(ACTIVE_REVIEW_STATES)).limit(1))
    if not moved:
        return old.rule_id, old.snapshot_id, rows
    snapshot = db.get(Snapshot, old.snapshot_id, options=[defer(Snapshot.items)]) if old.snapshot_id else None
    if snapshot and not snapshot_scope.applicable(db, snapshot, batch.warehouse):
        snapshot = None
    rule = active_rule(db, batch.warehouse)
    if rule.id == old.rule_id and (snapshot or not old.snapshot_id):
        return old.rule_id, old.snapshot_id, rows
    return rule.id, snapshot.id if snapshot else None, draft_rows(rows, rule, old.snapshot_id, snapshot)


def candidate(db, user, batch_id, data, *, lock=False):
    batch, version = current(db, user, batch_id, data.get("current_id"), data.get("revision"), lock)
    source = db.get(Warehouse, batch.warehouse)
    code = data.get("warehouse")
    demand(isinstance(code, str) and code and code != source.code, "请选择其他国家或仓库")
    admin = has_role(user, "ADMIN")
    demand(admin or code in user.warehouses, "没有该仓库的数据权限", 403)
    target = db.get(Warehouse, code, with_for_update={"read": True} if lock else None)
    demand(target is not None, "仓库不存在", 404)
    owner = db.get(User, batch.owner, with_for_update={"read": True} if lock else None)
    replacement = data.get("owner_id")
    successor = owner
    if not can_own(owner, code):
        demand(admin, "没有该仓库的数据权限", 403)
        demand(isinstance(replacement, str) and replacement, "请选择有目标仓权限的负责人")
        successor = db.get(User, replacement, with_for_update={"read": True} if lock else None)
        demand(can_own(successor, code), "接手人缺少对应仓库权限", 403)
        demand(not db.scalar(select(Batch.id).where(Batch.id == batch_id,
               plan_visibility.review_involvement(db, successor.id))), "接手人参与过所选计划的复审，请更换接手人", 409)
    else:
        demand(replacement in (None, "", owner.id), "当前负责人仍有目标仓权限，无需移交")
    draft = is_draft(batch, version)
    rows = None
    snapshot_id = data.get("snapshot_id") or None
    demand(snapshot_id is None or isinstance(snapshot_id, str), "请选择本仓快照")
    snapshot = db.get(Snapshot, version.snapshot_id, options=[defer(Snapshot.items)]) if version.snapshot_id else None
    original = db.get(Rule, version.rule_id)
    rule = original
    replace = draft and snapshot is not None and not snapshot_scope.applicable(db, snapshot, code)
    if replace:
        snapshot = db.get(Snapshot, snapshot_id) if snapshot_id else None
        demand(not snapshot_id or (snapshot and snapshot.warehouse == code), "请选择本仓快照")
    else:
        demand(snapshot_id is None, "请选择本仓快照")
    if draft:
        reopen_legacy_rejections(batch, version)
        rule = active_rule(db, code, lock=lock)
        rows = draft_rows(version.items, rule, version.snapshot_id, snapshot)
    reviewer = db.get(User, version.reviewer_id) if version.reviewer_id and version.state in ACTIVE_REVIEW_STATES else None
    unclaim = bool(version.reviewer_id and version.state in ACTIVE_REVIEW_STATES and (
        not reviewer or code not in reviewer.warehouses or not eligible_reviewer(reviewer, batch)
        or reviewer.id == successor.id))
    rounds = orders.headers(db, [batch.id]).get(batch.id, [])
    before = version_counts(version)
    after = summary(rows) if draft else before
    reset_overrides = sum(1 for r in version.items if r["input"].get("reference_origin") == "planner"
                          and not workbook_input(r["input"])) if replace else 0
    preview = {
        "source": location(source), "target": location(target), "version_id": version.id,
        "state": batch.state, "revision": version.revision, "draft": draft,
        "title": batch.title, "suggested_title": corrected_title(batch.title, source, target),
        "old_owner": owner.name, "owner": successor.name, "transfer": owner.id != successor.id,
        "rule": rule.name, "rule_changed": original.id != rule.id, "file_rows": after.get("plan_reference", 0),
        "snapshot_replaced": replace, "snapshot": snapshot.name if snapshot else None,
        "reset_overrides": reset_overrides,
        "rows": after["total"], "pending": after.get("PENDING", 0), "reviewed": before.get("reviewed", 0),
        "undo_reset": draft or unclaim, "unclaim": unclaim, "released": sum(r["total"] for r in rounds),
        "ordered": sum(r["done"] + r["partial"] for r in rounds),
        "unverified": sum(r["unknown"] for r in rounds),
    }
    preview["token"] = fingerprint([batch_id, user.id, preview, owner.id, successor.id, version.reviewer_id,
                                    rule.id, rule.revision, snapshot.id if snapshot else None, orders.stamp(rounds)])
    return preview, batch, version, successor, rule, snapshot, rows, rounds


def apply(db, user, batch_id, data):
    demand(data.get("confirmed") is True, "请先核对更正国家的影响")
    preview, batch, version, owner, rule, snapshot, rows, rounds = candidate(db, user, batch_id, data, lock=True)
    demand(data.get("token") == preview["token"], CHANGED, 409)
    old_code, old_owner, old_title = batch.warehouse, batch.owner, batch.title
    old_snapshot, old_rule = version.snapshot_id, version.rule_id
    batch.warehouse = preview["target"]["code"]
    batch.owner = owner.id
    if data.get("update_title") is True:
        batch.title = preview["suggested_title"]
    if preview["transfer"]:
        audit(db, user, "移交计划", batch.warehouse, batch.id, version.id,
              from_id=old_owner, from_name=preview["old_owner"], to_id=owner.id, to_name=owner.name,
              reason="更正计划国家，原负责人无目标仓权限")
    before = None
    if rows is not None:
        before = version.items
        version.items = rows
        version.rule_id = rule.id
        version.snapshot_id = snapshot.id if snapshot else None
        batch.updated_at = now()
    elif preview["unclaim"]:
        version.reviewer_id = version.reviewer_name = None
        version.state = batch.state = "SUBMITTED"
    version.revision += 1
    # No pre-move action may write against this warehouse, including an old order form.
    if preview["undo_reset"]:
        plan_undo.forget(db, version.id)
    else:
        for stack in (PlanUndo, PlanRedo):
            db.execute(update(stack).where(stack.version_id == version.id, stack.revision == preview["revision"])
                       .values(revision=version.revision))
    for entry in rounds:
        marker = db.get(OrderRound, entry["id"], with_for_update=True, populate_existing=True)
        if marker is not None:
            demand(marker.revision == entry["revision"], CHANGED, 409)
            marker.revision += 1
        else:
            db.add(OrderRound(version_id=entry["id"], revision=1, verified=False, counts={"unknown": entry["total"]}))
    db.execute(update(WorkflowMail).where(
        WorkflowMail.batch_id == batch.id, WorkflowMail.warehouse == old_code,
        WorkflowMail.state.in_(("QUEUED", "RUNNING", "RETRY", "WAITING_EMAIL"))
    ).values(state="CANCELLED", last_error="PLAN_MARKET_CHANGED", lease_until=0, destination=None, lease_token=None))
    db.execute(update(NotificationEvent).where(
        NotificationEvent.payload["batch_id"].as_string() == batch.id, NotificationEvent.state == "QUEUED"
    ).values(state="CANCELLED").execution_options(synchronize_session=False))
    audit(db, user, MOVED, batch.warehouse, batch.id, version.id,
          actor_role="ADMIN" if has_role(user, "ADMIN") else "PLANNER", state=preview["state"],
          old_warehouse=old_code, new_warehouse=batch.warehouse, old_market=preview["source"]["market"],
          new_market=preview["target"]["market"], old_title=old_title, new_title=batch.title,
          old_rule=old_rule, new_rule=rule.id, old_snapshot=old_snapshot, new_snapshot=version.snapshot_id,
          reviewed=preview["reviewed"], released=preview["released"], ordered=preview["ordered"],
          unclaim=preview["unclaim"], material_before=before, material_after=rows)
    db.flush()
    message = f"{batch.title} 已更正至{preview['target']['name']}"
    if owner.id != user.id:
        notify(db, batch, message, recipient=owner.id)
    if version.state in ACTIVE_REVIEW_STATES:
        event = notify(db, batch, message, kind="SUBMITTED")
        audience = {version.reviewer_id: "reviewer"} if version.reviewer_id else review_pool(db, batch)
        event.payload = {**event.payload, "audience": audience}
    return {"id": batch.id, "title": batch.title, "warehouse": batch.warehouse, "revision": version.revision,
            "can_open": batch.warehouse in user.warehouses and (
                batch.owner == user.id or db.scalar(select(Batch.id).where(Batch.id == batch.id,
                plan_visibility.visible_batch_filter(db, user))) is not None)}
