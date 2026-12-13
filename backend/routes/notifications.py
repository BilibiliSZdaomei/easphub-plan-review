"""Read and acknowledge workflow notifications."""

from fastapi import APIRouter, Depends
from sqlalchemy import select

from ..api_common import context
from ..db import (
    Batch,
    Notification,
)
from ..exceptions import demand

router = APIRouter()


@router.get("/notifications")
def notifications(all: bool = False, ctx=Depends(context, scope="function")):
    from ..notification_inbox import accessible, display_notice

    db, user = ctx
    query = (
        select(Notification, Batch.state)
        .join(Batch, Batch.id == Notification.batch_id)
        .where(*accessible(db, user))
        .order_by(Notification.created_at.desc(), Notification.id.desc())
    )
    return [
        {
            "id": n.id,
            "batch_id": n.batch_id,
            "text": display_notice(n.text, n.kind, state),
            "seen": n.seen,
            "at": n.created_at,
        }
        for n, state in db.execute(query if all else query.limit(100))
    ]


@router.get("/notification-inbox")
def notification_inbox(
    tab: str = "all",
    warehouse: str = "",
    kind: str = "",
    page: int = 1,
    size: int = 20,
    batch_id: str = "",
    ctx=Depends(context, scope="function"),
):
    from ..notification_inbox import inbox

    demand(1 <= size <= 100, "通知页大小无效")
    return inbox(*ctx, tab, warehouse, kind, page, size, batch_id=batch_id)


@router.post("/notification-inbox/seen")
def mark_filtered_notifications(data: dict, ctx=Depends(context, scope="function")):
    from ..notification_inbox import mark_filtered

    return mark_filtered(
        *ctx, data.get("tab", "all"), data.get("warehouse", ""), data.get("kind", ""), data.get("before")
    )


@router.post("/notifications/{note_id}/seen")
def mark_seen(note_id: str, ctx=Depends(context, scope="function")):
    from ..notification_inbox import mark

    return mark(*ctx, note_id)
