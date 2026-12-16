"""One planner nudge per submission and one timeout per uninterrupted wait."""
import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import defer

from .account_email import notification_email
from .auth import role, scope
from .db import Batch, NotificationEvent, User, Version, begin_report_snapshot, now, transaction
from .exceptions import demand
from .review_recipients import claim_audience, eligible_reviewer, review_pool
from .workflow_outbox import enqueue
from .workflow_smtp import smtp_enabled

UNCLAIMED = "UNCLAIMED_24H"
IDLE = "IDLE_48H"
MANUAL = "REVIEW_NUDGE"
REMINDERS = (MANUAL, UNCLAIMED, IDLE)
WAIT = timedelta(hours=24)
QUIET = timedelta(hours=48)


def event_id(kind, version_id, last_activity=None):
    # Moving into and out of the bin invalidates old editors but is not review activity.
    epoch = last_activity if kind == IDLE else ""
    return hashlib.sha256(f"review/{kind}/{version_id}/{epoch}".encode()).hexdigest()[:32]


def add_nudge_status(db, user, rows):
    pending = {event_id(MANUAL, b["current_id"]): b for b in rows
               if b["owner"] == user.id and b["state"] in ("SUBMITTED", "IN_REVIEW")}
    keys = list(pending)
    for start in range(0, len(keys), 500):
        ids = keys[start:start + 500]
        sent = dict(db.execute(select(NotificationEvent.id, NotificationEvent.created_at)
                               .where(NotificationEvent.id.in_(ids))).all())
        for key in ids:
            pending[key]["review_nudge"] = {"at": sent.get(key), "smtp": smtp_enabled()}


def audience_for(db, batch, version, kind):
    if version.state == "IN_REVIEW":
        reviewer = db.get(User, version.reviewer_id) if version.reviewer_id else None
        if eligible_reviewer(reviewer, batch):
            return {reviewer.id: "reviewer"}
        # An invalid assignment becomes claimable again, never mail the former reviewer.
        return {} if kind == IDLE else review_pool(db, batch)
    if kind == MANUAL:
        owner = db.get(User, batch.owner)
        return claim_audience(db, batch, version, owner) or review_pool(db, batch)
    return review_pool(db, batch)


def record(db, batch, version, kind, audience, stamp):
    actor = db.get(User, batch.owner)
    texts = {
        MANUAL: f"{actor.name} 提醒你处理「{batch.title}」的复审",
        UNCLAIMED: f"「{batch.title}」提交已满 24 小时，请领取复审",
        IDLE: f"「{batch.title}」连续 48 小时没有复审操作，请继续处理",
    }
    event = NotificationEvent(
        id=event_id(kind, version.id, batch.updated_at), created_at=stamp,
        payload={"kind": "REMINDER", "reminder": kind, "warehouse": batch.warehouse,
                 "batch_id": batch.id, "version_id": version.id, "owner": batch.owner,
                 "text": texts[kind], "audience": audience},
    )
    db.add(event)
    db.flush()
    if smtp_enabled():
        enqueue(db, event, kind, batch, version, actor, reminder_revision=version.revision)
    return event


def nudge(db, user, version_id, data):
    role(user, "PLANNER")
    begin_report_snapshot(db, will_write=True)
    version = db.scalar(select(Version).where(Version.id == version_id).options(defer(Version.items))
                        .with_for_update())
    demand(version is not None, "计划版本不存在", 404)
    batch = db.scalar(select(Batch).where(Batch.id == version.batch_id).with_for_update())
    scope(user, batch.warehouse)
    demand(user.id == batch.owner, "仅计划创建人可以催单", 403)
    demand(batch.current_id == version.id and batch.state == version.state
           and version.state in ("SUBMITTED", "IN_REVIEW"), "当前版本已无需催单，请刷新计划", 409)
    existing = db.scalar(select(NotificationEvent).where(
        NotificationEvent.id == event_id(MANUAL, version.id)).with_for_update())
    if existing:
        return {"at": existing.created_at, "duplicate": True}
    demand(data.get("revision") == version.revision, "复审进度已变化，请刷新后确认", 409)
    audience = audience_for(db, batch, version, MANUAL)
    demand(audience, "本仓暂无可接收提醒的复审员，请联系管理员", 409)
    event = record(db, batch, version, MANUAL, audience, now())
    addresses = sum(bool(notification_email(u)) for u in db.scalars(select(User).where(User.id.in_(audience))))
    return {"at": event.created_at, "duplicate": False, "recipients": len(audience),
            "queued": addresses if smtp_enabled() else 0, "smtp": smtp_enabled()}


def due_kind(state, submitted, updated, at):
    if state not in ("SUBMITTED", "IN_REVIEW"):
        return None
    try:
        start = datetime.fromisoformat((submitted if state == "SUBMITTED" else updated) or "")
    except ValueError:
        return None
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if state == "SUBMITTED":
        return UNCLAIMED if at - start >= WAIT else None
    return IDLE if at - start >= QUIET else None


def scan_due(at=None):
    """Poll headers only. Lock and recheck each candidate in a short separate transaction."""
    at = at or datetime.now(timezone.utc)
    with transaction() as db:
        rows = db.execute(select(Version.id, Version.state, Version.submitted_at, Batch.updated_at)
                          .join(Batch, (Batch.current_id == Version.id) & (Batch.id == Version.batch_id))
                          .where(Batch.state.in_(("SUBMITTED", "IN_REVIEW")), Batch.state == Version.state))
        candidates = {event_id(kind, vid, updated): vid for vid, state, submitted, updated in rows
                      if (kind := due_kind(state, submitted, updated, at))}
        keys = list(candidates)
        for start in range(0, len(keys), 500):
            for known in db.scalars(select(NotificationEvent.id).where(NotificationEvent.id.in_(keys[start:start + 500]))):
                candidates.pop(known, None)
    created = 0
    for key, vid in candidates.items():
        try:
            with transaction() as db:
                begin_report_snapshot(db, will_write=True)
                version = db.scalar(select(Version).where(Version.id == vid).options(defer(Version.items))
                                    .with_for_update())
                if not version:
                    continue
                batch = db.scalar(select(Batch).where(Batch.id == version.batch_id).with_for_update())
                if not batch or batch.current_id != vid or batch.state != version.state:
                    continue
                kind = due_kind(version.state, version.submitted_at, batch.updated_at, at)
                if not kind or event_id(kind, vid, batch.updated_at) != key or db.get(NotificationEvent, key):
                    continue
                audience = audience_for(db, batch, version, kind)
                if not audience:
                    continue
                record(db, batch, version, kind, audience, at.isoformat())
            created += 1
        except IntegrityError:
            # Two workers can discover the same expiration before either commits.
            with transaction() as db:
                if not db.get(NotificationEvent, key):
                    raise
    return created


def still_needed(db, item):
    if item.kind not in REMINDERS:
        return True
    current = db.execute(select(Batch.state, Version.reviewer_id, Version.revision)
                         .join(Version, Version.id == Batch.current_id)
                         .where(Batch.id == item.batch_id, Version.id == item.version_id,
                                Batch.state == Version.state)).one_or_none()
    if not current or current.state != item.payload["state"]:
        return False
    if current.state == "SUBMITTED":
        return True
    if current.state != "IN_REVIEW" or current.revision != item.payload.get("reminder_revision"):
        return False
    if current.reviewer_id == item.recipient_id:
        return True
    if item.kind == MANUAL and item.payload.get("recipient_policy") == "review_pool":
        assignee = db.get(User, current.reviewer_id) if current.reviewer_id else None
        return not eligible_reviewer(assignee, db.get(Batch, item.batch_id))
    return False
