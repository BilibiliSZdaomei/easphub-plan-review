"""Record workflow notifications and enqueue delivery in the caller transaction."""

from ..db import NotificationEvent, now, uid
from ..workflow_outbox import enqueue as enqueue_workflow_mail


def notify(db, batch, text, reviewers=False, recipient=None, *, kind="GENERAL"):
    event = NotificationEvent(
        id=uid(),
        created_at=now(),
        payload={
            "warehouse": batch.warehouse,
            "batch_id": batch.id,
            "owner": batch.owner,
            "text": text,
            "reviewers": reviewers,
            "recipient": recipient,
            "kind": kind,
            "version_id": batch.current_id,
        },
    )
    db.add(event)
    return event


def workflow_notice(db, batch, version, actor, kind, text, audience, **counts):
    inbox_kind = {
        "RESUBMITTED": "SUBMITTED",
        "RELEASE_RETURN": "RETURNED",
        "APPROVED": "FINALIZED",
        "REJECTED": "FINALIZED",
    }.get(kind, kind)
    event = notify(db, batch, text, kind=inbox_kind)
    event.payload = {**event.payload, "audience": audience}
    enqueue_workflow_mail(db, event, kind, batch, version, actor, **counts)
