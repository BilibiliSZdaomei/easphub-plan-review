"""Plan lifecycle outside review. Only the batch is hidden, never rewrite review decisions."""
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import aliased, defer

from .auth import role, scope
from .db import (
    Audit, Batch, Job, MaterialEvent, Notification, NotificationEvent, PlanRedo, PlanUndo,
    User, Version, Warehouse, WorkflowMail, audit, begin_report_snapshot, now,
)
from .models import OrderEntry, OrderRound, ReleaseObservation, ReviewVisit
from .exceptions import demand
from .plan_visibility import TRASHED
from .roles import has_role
from .rules import fingerprint

MOVE = "移入计划回收站"
CHANGED = "计划已发生变化，请刷新后重新确认"
BIN_CHANGED = "回收站内容已变化，请刷新并重新确认"


def can_move(user, batch, version):
    if has_role(user, "ADMIN"):
        return True
    return (has_role(user, "PLANNER") and batch.owner == user.id
            and batch.warehouse in user.warehouses and batch.state == version.state == "DRAFT"
            and version.seq == 1 and not version.submitted_at)


def management_filter(user):
    role(user, "ADMIN")
    return Batch.state != TRASHED


def management(db, user):
    """Minimal cross-warehouse index. This does not grant access to a plan's content."""
    stmt = (
        select(Batch.id, Batch.number, Batch.title, Batch.warehouse, Warehouse.name.label("warehouse_name"),
               Batch.owner, User.name.label("owner_name"), Batch.period, Batch.state, Batch.updated_at,
               Batch.current_id, Version.revision)
        .join(User, User.id == Batch.owner)
        .join(Warehouse, Warehouse.code == Batch.warehouse)
        .join(Version, (Version.id == Batch.current_id) & (Version.batch_id == Batch.id))
        .where(management_filter(user))
        .order_by(Batch.updated_at.desc(), Batch.id)
    )
    return [dict(row) for row in db.execute(stmt).mappings()]


def move(db, user, batch_id, data):
    demand(data.get("confirmed") is True, "请确认删除这份计划")
    begin_report_snapshot(db, will_write=True)
    # Match the review lock order and reject confirmations from an outdated list.
    version = db.scalar(select(Version).options(defer(Version.items))
                        .where(Version.batch_id == batch_id, Version.id == data.get("current_id"))
                        .with_for_update())
    batch = db.scalar(select(Batch).where(Batch.id == batch_id).with_for_update())
    demand(batch and batch.state != TRASHED and version and batch.current_id == version.id, CHANGED, 409)
    admin = has_role(user, "ADMIN")
    if not admin:
        scope(user, batch.warehouse)
        demand(can_move(user, batch, version), "仅可删除本人从未提交的草稿", 403)
        submitted = db.scalar(select(Audit.id).where(Audit.batch_id == batch_id,
                                                    Audit.action == "提交复审").limit(1))
        demand(not submitted, "已提交过的计划仅管理员可删除", 403)
    demand(version.revision == data.get("revision"), CHANGED, 409)
    demand(data.get("expected_title", batch.title) == batch.title, CHANGED, 409)
    audit(db, user, MOVE, batch.warehouse, batch.id, version.id,
          previous_state=batch.state, shared=admin)
    batch.state = TRASHED
    # Invalidate open editors, including concurrent optimistic SQLite writes. Move
    # the undo/redo heads with the revision so the draft stays editable after recovery.
    old = version.revision
    version.revision = old + 1
    for stack in (PlanUndo, PlanRedo):
        db.execute(update(stack).where(stack.version_id == version.id, stack.revision == old)
                   .values(revision=old + 1))
    db.execute(update(WorkflowMail).where(
        WorkflowMail.batch_id == batch.id, WorkflowMail.state.in_(("QUEUED", "RUNNING", "RETRY", "WAITING_EMAIL"))
    ).values(state="CANCELLED", last_error="PLAN_TRASHED", lease_until=0, destination=None, lease_token=None))
    return {"id": batch_id}


def entries(db, user, *, lock=False, batch_id=None):
    role(user, "PLANNER")
    admin = has_role(user, "ADMIN")
    # Audit timestamps are serialized per batch by db.audit. Resolve the latest move
    # BEFORE checking the bucket; a restored plan can be deleted again by another role.
    event = aliased(Audit)
    latest = (select(event.id).where(event.batch_id == Batch.id, event.action == MOVE)
              .order_by(event.created_at.desc(), event.id.desc()).limit(1).correlate(Batch).scalar_subquery())
    stmt = (select(Batch, Audit, User.name, Warehouse.name).select_from(Batch)
            .join(Audit, Audit.id == latest)
            .join(User, User.id == Batch.owner)
            .join(Warehouse, Warehouse.code == Batch.warehouse)
            .where(Batch.state == TRASHED, Audit.detail["shared"].as_boolean() == admin)
            .order_by(Batch.id))
    if not admin:
        stmt = stmt.where(Audit.user_id == user.id, Batch.owner == user.id)
    if batch_id is not None:
        stmt = stmt.where(Batch.id == batch_id)
    return db.execute(stmt.with_for_update() if lock else stmt).all()


def token(rows):
    return fingerprint([event.id for _, event, *_ in rows])


def list_bin(db, user):
    rows = entries(db, user)
    items = [dict(id=b.id, number=b.number, title=b.title, period=b.period, warehouse=b.warehouse,
                  warehouse_name=warehouse, owner_name=owner, state=e.detail["previous_state"],
                  deleted_by=e.detail["actor_name"], deleted_at=e.created_at, entry_id=e.id)
             for b, e, owner, warehouse in rows]
    items.sort(key=lambda item: item["deleted_at"], reverse=True)
    return {"shared": has_role(user, "ADMIN"), "token": token(rows), "items": items}


def restore(db, user, batch_id, data):
    begin_report_snapshot(db, will_write=True)
    rows = entries(db, user, batch_id=batch_id, lock=True)
    demand(rows, "回收站中没有这份计划", 404)
    batch, event, *_ = rows[0]
    demand(event.id == data.get("entry_id"), BIN_CHANGED, 409)
    batch.state = event.detail["previous_state"]
    audit(db, user, "恢复计划", batch.warehouse, batch.id, batch.current_id, entry_id=event.id)
    return {"id": batch.id, "state": batch.state}


def purge(db, batches, user):
    ids = [b.id for b in batches]
    versions = select(Version.id).where(Version.batch_id.in_(ids))
    # Copies need both the source file AND the job's digest, layout and catalog edits.
    # Keep committed imports private even after their originating plan is purged.
    from .storage_inventory import PURGED, belongs, category
    jobs = Job.committed_id.is_(None) & or_(
        Job.payload["batch_id"].as_string().in_(ids), Job.payload["version_id"].as_string().in_(versions),
        Job.payload["metadata"]["批次"].as_string().in_([b.number for b in batches]))
    detached = []
    for jid, kind, state, finished, source, output in db.execute(select(
            Job.id, Job.kind, Job.state, Job.finished_at, Job.payload['file_id'].as_string(),
            Job.result['file_id'].as_string()).where(jobs).with_for_update()):
        name = source if kind == 'import' else output
        if belongs(name, jid):
            group = category(kind, 'FAILED' if state == 'QUEUED' else state, None, False)
            if group != 'protected':
                detached.append([name, group, finished or now()])
    if detached:
        audit(db, user, PURGED, files=detached)
    events = NotificationEvent.payload["batch_id"].as_string().in_(ids)
    for model, predicate in ((Job, jobs), (NotificationEvent, events)):
        busy = db.scalar(select(model.id).where(predicate, model.state == "RUNNING").limit(1).with_for_update())
        demand(not busy, "相关任务正在处理，请稍后再清空", 409)
        db.execute(delete(model).where(predicate).execution_options(synchronize_session=False))
    for model in (OrderEntry, OrderRound, ReviewVisit, ReleaseObservation, PlanUndo, PlanRedo):
        db.execute(delete(model).where(model.version_id.in_(versions)).execution_options(synchronize_session=False))
    for model in (Notification, WorkflowMail, MaterialEvent, Audit, Version):
        db.execute(delete(model).where(model.batch_id.in_(ids)))
    db.execute(delete(Batch).where(Batch.id.in_(ids), Batch.state == TRASHED))


def empty(db, user, data):
    demand(data.get("confirmed") is True, "请确认永久删除回收站内的计划")
    begin_report_snapshot(db, will_write=True)
    rows = entries(db, user, lock=True)
    demand(rows and token(rows) == data.get("token") and data.get("count") == len(rows), BIN_CHANGED, 409)
    # Limit bind variables on SQLite, still one atomic transaction across all chunks.
    for start in range(0, len(rows), 200):
        batches = [b for b, *_ in rows[start:start + 200]]
        audit(db, user, "清空计划回收站", shared=has_role(user, "ADMIN"),
              plans=[{"number": b.number, "id": b.id} for b in batches])
        purge(db, batches, user)
    return {"count": len(rows)}
