"""Only outstanding tasks may ask for action. Result receipts retain their own round."""

from sqlalchemy import select, update

from .db import Batch, Version, WorkflowMail
from .review_recipients import eligible_reviewer

UNCLAIMED = "UNCLAIMED_24H"
IDLE = "IDLE_48H"
MANUAL = "REVIEW_NUDGE"
REMINDERS = (MANUAL, UNCLAIMED, IDLE)
SUBMISSIONS = ("SUBMITTED", "RESUBMITTED")
ASSIGNMENTS = ("CLAIMED", "TRANSFERRED")
RETURNS = ("RETURNED", "RELEASE_RETURN")
TASKS = SUBMISSIONS + ASSIGNMENTS + REMINDERS
CLOSING = ASSIGNMENTS + RETURNS + ("APPROVED", "REJECTED")
UNSENT = ("QUEUED", "WAITING_EMAIL", "RETRY", "RUNNING")


def supersede_tasks(db, kind, batch_id, reviewed_id, audience):
    """Retire an earlier job in the same commit, even if the new audience is empty.

    Never touch a checkpointed SMTP transaction or an outcome with release authority.
    A timeout replaces queued requests only for recipients of the new notice.
    """
    if kind not in CLOSING and kind not in REMINDERS:
        return
    mail = WorkflowMail
    stmt = update(mail).where(
        mail.batch_id == batch_id, mail.version_id == reviewed_id, mail.state.in_(UNSENT),
    )
    if kind in CLOSING:
        stmt = stmt.where(mail.kind.in_(TASKS))
        reason = "REVIEW_MOVED"
    else:
        if not audience:
            return
        replace = {
            UNCLAIMED: (*SUBMISSIONS, MANUAL),
            IDLE: ("TRANSFERRED", MANUAL),
            MANUAL: (UNCLAIMED, IDLE),
        }[kind]
        stmt = stmt.where(mail.kind.in_(replace), mail.recipient_id.in_(audience))
        reason = "NEWER_REMINDER"
    db.execute(stmt.values(state="CANCELLED", last_error=reason, destination=None, lease_token=None,
                           next_attempt_at=0, lease_until=0).execution_options(synchronize_session=False))


def still_needed(db, item):
    if item.kind not in TASKS:
        return True
    payload = item.payload or {}
    current = db.execute(
        select(Batch.state, Version.reviewer_id, Version.revision)
        .join(Version, (Version.id == Batch.current_id) & (Version.batch_id == Batch.id))
        .where(Batch.id == item.batch_id, Version.id == item.version_id, Batch.state == Version.state)
    ).one_or_none()
    if not current:
        # Legacy summary-only imports may have no corresponding application record.
        return item.kind not in REMINDERS and not payload.get("version_id") and not payload.get("state")
    if item.kind in SUBMISSIONS or item.kind == UNCLAIMED:
        return current.state == "SUBMITTED"
    if item.kind == MANUAL and payload.get("state") == "SUBMITTED":
        return current.state == "SUBMITTED"
    if current.state != "IN_REVIEW":
        return False
    if item.kind == "CLAIMED":
        return current.reviewer_id == payload.get("actor_id") and current.reviewer_id != item.recipient_id
    if item.kind == "TRANSFERRED":
        return current.reviewer_id == item.recipient_id
    if current.revision != payload.get("reminder_revision") or payload.get("state") != "IN_REVIEW":
        return False
    if current.reviewer_id == item.recipient_id:
        return True
    if item.kind == MANUAL and payload.get("recipient_policy") == "review_pool":
        from .db import User
        assignee = db.get(User, current.reviewer_id) if current.reviewer_id else None
        return not eligible_reviewer(assignee, db.get(Batch, item.batch_id))
    return False


def revision_already_sent(db, item):
    """A later submission changes the next step, never the original decision or its quantities."""
    if item.kind not in RETURNS:
        return False
    return db.scalar(
        select(Batch.id).where(Batch.id == item.batch_id, Batch.current_id == item.version_id,
                               Batch.state == "RETURNED")
    ) is None
