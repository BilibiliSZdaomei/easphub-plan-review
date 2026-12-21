"""Plan audit, review ledger, material history and comparisons."""

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select

from .. import review_ledger
from ..api_common import context
from ..audit_identity import action_role, actor_display, actor_name
from ..db import (
    Audit,
    User,
)
from ..exceptions import demand
from ..plans import access as plan_access

router = APIRouter()


@router.get("/versions/{version_id}/activity")
def version_activity(
    version_id: str, page: int = 1, page_size: int = 12, ctx=Depends(context, scope="function")
):
    db, user = ctx
    batch, version = plan_access.read_projection(db, user, version_id, rows=False)
    scope_filter = (Audit.batch_id == batch.id, Audit.version_id == version.id)
    total = db.scalar(select(func.count(Audit.id)).where(*scope_filter)) or 0
    size = min(30, max(1, page_size))
    page = min(max(page, 1), max(1, (total + size - 1) // size))
    events = (
        select(Audit, User.name)
        .outerjoin(User, User.id == Audit.user_id)
        .where(*scope_filter)
        .order_by(Audit.created_at.desc(), Audit.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    items = []
    for event, actor in db.execute(events):
        detail = event.detail or {}
        record = {
            key: detail[key]
            for key in (
                "operation",
                "old_title",
                "new_title",
                "old_warehouse",
                "new_warehouse",
                "old_market",
                "new_market",
                "reason",
                "decision",
                "rows",
                "count",
                "outcome",
                "approved",
                "rejected",
                "reviewed_approved",
                "reviewed_rejected",
                "reviewed_exception",
                "unreviewed",
                "batch_approved",
                "exception_approved",
                "warning_rows",
                "released_count",
                "filtered",
                "source_number",
                "source_seq",
                "material_codes",
                "reviewer_name",
                "from_reviewer_name",
                "progress",
            )
            if key in detail
        }
        if "changes" in detail:
            record["count"] = len(detail["changes"])
        if "ids" in detail:
            record["selected_count"] = len(detail["ids"])
        if detail.get("override"):
            record["reason"] = detail["override"].get("reason")
        name = actor_name(event.action, detail, actor)
        role_code = action_role(event.action, detail)
        items.append(
            {
                "id": event.id,
                "action": event.action,
                "at": event.created_at,
                "actor": name,
                "actor_role": role_code,
                "actor_display": actor_display(name, role_code),
                "detail": record,
            }
        )
    return {"items": items, "total": total, "page": page, "page_size": size}


@router.get("/versions/{version_id}/review-ledger")
def review_records(
    version_id: str,
    handoff: str = "",
    q: str = "",
    status: str = "",
    page: int = 1,
    ctx=Depends(context, scope="function"),
):
    db, user = ctx
    batch, version = plan_access.read_projection(db, user, version_id, rows=True)
    return review_ledger.list_page(db, batch, version, handoff, q, status, page)


@router.get("/versions/{version_id}/material-trail")
def material_activity(
    version_id: str,
    material_code: str = "",
    handoff: str = "",
    q: str = "",
    page: int = 1,
    event_id: str = "",
    ctx=Depends(context, scope="function"),
):
    from .. import material_trail

    db, user = ctx
    batch, version = plan_access.read_projection(db, user, version_id, rows=False)
    return material_trail.page(
        db, batch, version, material_code=material_code, handoff=handoff, page=page, q=q, event_id=event_id
    )


@router.get("/versions/{version_id}/material-trail.xlsx")
def material_activity_workbook(
    version_id: str,
    material_code: str = "",
    handoff: str = "",
    lang: str = "zh-CN",
    ctx=Depends(context, scope="function"),
):
    from urllib.parse import quote

    from .. import material_trail

    db, user = ctx
    batch, version = plan_access.read_projection(db, user, version_id, rows=False)
    content = material_trail.workbook(
        db, batch, version, material_code=material_code, handoff=handoff, lang=lang
    )
    scope_label = (
        ("Handoff" if lang == "en" else "交接时点")
        if handoff
        else ("History" if lang == "en" else "操作记录")
    )
    code_suffix = "-" + material_code[:64] if material_code else ""
    name = f"{batch.number}-V{version.seq}-{scope_label}{code_suffix}.xlsx"
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/versions/{version_id}/review-ledger.xlsx")
def review_records_workbook(
    version_id: str, handoff: str = "", lang: str = "zh-CN", ctx=Depends(context, scope="function")
):
    from urllib.parse import quote

    db, user = ctx
    batch, version = plan_access.read_projection(db, user, version_id, rows=True)
    content = review_ledger.workbook(db, batch, version, handoff, lang)
    name = f"{batch.number}-V{version.seq}-" + ("Handoff" if handoff else "Review") + "-detail.xlsx"
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name),
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/versions/{version_id}/diff")
def diff_versions(version_id: str, against: str, ctx=Depends(context, scope="function")):
    db, user = ctx
    batch, v = plan_access.version_access(db, user, version_id, lock=False)
    other, old = plan_access.version_access(db, user, against, lock=False)
    demand(batch.id == other.id, "只能比较同一批次的版本")
    from ..comparison import compare_items

    changes = compare_items(old.items, v.items)
    return {
        **changes,
        "rule_changed": v.rule_id != old.rule_id,
        "snapshot_changed": v.snapshot_id != old.snapshot_id,
        "from_version": {"id": old.id, "seq": old.seq},
        "to_version": {"id": v.id, "seq": v.seq},
    }
