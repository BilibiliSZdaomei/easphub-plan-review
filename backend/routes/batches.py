"""Plan list, versions, release information and plan-level actions."""

from typing import Literal

from ..transport import valuation_date
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased, defer, load_only

from .. import (
    orders,
    part_volumes,
    plan_values,
    plan_bin,
    plan_overview,
    plan_undo,
    plan_visibility,
    releases,
    review_workflow,
    review_reminders,
    snapshot_scope,
)
from .. import quantity_review as qr
from ..api_common import context, once
from ..auth import role, scope
from ..db import (
    Audit,
    Batch,
    PartVolume,
    Snapshot,
    User,
    Version,
    Warehouse,
    audit,
    begin_report_snapshot,
    now,
)
from ..exceptions import demand
from ..http_compression import PlanReadRoute
from ..markets import EUROPE, MARKET_NAMES, market_key
from ..plans import access as plan_access
from ..plans import drafts as plan_drafts
from ..plans import market as plan_market
from ..plans import names as plan_names
from ..roles import has_role

router = APIRouter()
plan_reads = APIRouter(route_class=PlanReadRoute)


@plan_reads.get("/batches")
def batches(ctx=Depends(context, scope="function")):
    return summaries(*ctx)


@plan_reads.get("/order-queue")
def order_queue(ctx=Depends(context, scope="function")):
    db,user=ctx
    begin_report_snapshot(db)
    released=select(Version.batch_id).where(Version.state.in_(("APPROVED",releases.SPLIT)))
    return [b for b in summaries(db,user,released) if b.get("orders")]


@plan_reads.get("/batch-page")
def queue_page(view: str="home", page: int=Query(1,ge=1), category: str="all", state: str="all",
               owner: str="", warehouse: str="", period: str="", start: str="", end: str="",
               search: str=Query("", max_length=512), aliases: list[str]=Query(default=[]),
               ctx=Depends(context, scope="function")):
    from ..queue_page import select_page
    db,user=ctx
    begin_report_snapshot(db)
    translations = dict(x.split("=",1) for x in aliases if "=" in x)
    ids,meta=select_page(db,user,view,page,category,state,owner,warehouse,period,start,end,search,translations)
    by_id={b["id"]:b for b in summaries(db,user,ids)} if ids else {}
    return {**meta,"rows":[by_id[i] for i in ids if i in by_id]}


def summaries(db,user,ids=None):
    reviewer = aliased(User)
    plans = (
        select(Batch, Version, User.name, Warehouse.name, reviewer)
        .join(Version, (Version.batch_id == Batch.id) & (Version.id == Batch.current_id))
        .join(User, User.id == Batch.owner)
        .join(Warehouse, Warehouse.code == Batch.warehouse)
        .outerjoin(reviewer, reviewer.id == Version.reviewer_id)
        .options(
            defer(Version.items),
            load_only(reviewer.id, reviewer.active, reviewer.roles, reviewer.warehouses),
        )
        .where(plan_visibility.visible_batch_filter(db, user))
        .order_by(Batch.updated_at.desc())
    )
    if ids is not None:
        plans = plans.where(Batch.id.in_(ids))
    rows = [
        dict(
            plan_access.batch_summary(
                b, v, owner, warehouse, plan_access.effective_assignment(b, v, assigned)
            ),
            can_delete=plan_bin.can_move(user, b, v),
            can_rename=plan_names.can_rename(user, b, v),
            _created=v.created_at,
            _submitted=v.submitted_at,
        )
        for b, v, owner, warehouse, assigned in db.execute(plans)
    ]
    reviewable = [b["id"] for b in rows if b["state"] in plan_access.ACTIVE_REVIEW_STATES]
    if reviewable:
        previous = set(db.scalars(select(Audit.batch_id).where(
            Audit.batch_id.in_(reviewable), Audit.action == "移交计划",
            Audit.detail["from_id"].as_string() == user.id)))
        for row in rows:
            if row["id"] in previous:
                row["previous_owner"] = True
    review_reminders.add_nudge_status(db, user, rows)
    review_workflow.queue(db, user, rows)
    orders.attach(db, rows)
    return rows


class PlanVisibilityRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)
    management: bool = False
    include_labels: bool = False


@router.post("/plan-visibility")
def plan_visibility_check(data: PlanVisibilityRequest, ctx=Depends(context, scope="function")):
    """Recheck only displayed IDs. Missing, deleted and inaccessible plans are indistinguishable."""
    db, user = ctx
    allowed = (plan_bin.management_filter(user) if data.management
               else plan_visibility.visible_batch_filter(db, user))
    query = select(Batch.id).where(Batch.id.in_(data.ids), allowed)
    if data.include_labels:
        rows = db.execute(query.add_columns(Batch.title, Batch.warehouse)).all()
        return {"visible_ids": [r.id for r in rows],
                "labels": {r.id: {"title": r.title, "warehouse": r.warehouse} for r in rows}}
    return {"visible_ids": db.scalars(query).all()}


@router.get("/plan-management")
def plan_management(ctx=Depends(context, scope="function")):
    return plan_bin.management(*ctx)


@router.get("/plan-bin")
def recycled_plans(ctx=Depends(context, scope="function")):
    return plan_bin.list_bin(*ctx)


@router.get("/batches/{batch_id}/countries")
def country_options(batch_id: str, current_id: str, revision: int, ctx=Depends(context, scope="function")):
    db, user = ctx
    begin_report_snapshot(db)
    return plan_market.options(db, user, batch_id, current_id, revision)


@router.post("/batches/{batch_id}/country-preview")
def preview_country(batch_id: str, data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    begin_report_snapshot(db)
    return plan_market.candidate(db, user, batch_id, data)[0]


@router.post("/batches/{batch_id}/country")
def change_country(batch_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    begin_report_snapshot(db, will_write=True)
    return once(db, user, request, data, lambda: plan_market.apply(db, user, batch_id, data),
                replay_conflicts=True)


@router.post("/batches/{batch_id}/rename")
def rename_plan(batch_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    begin_report_snapshot(db, will_write=True)
    return once(db, user, request, data, lambda: plan_names.rename(db, user, batch_id, data),
                replay_conflicts=True)


@router.post("/batches/{batch_id}/trash")
def trash_plan(batch_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    return once(db, user, request, data, lambda: plan_bin.move(db, user, batch_id, data),
                replay_conflicts=True)


@router.post("/plan-bin/{batch_id}/restore")
def restore_plan(batch_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    return once(db, user, request, data, lambda: plan_bin.restore(db, user, batch_id, data),
                replay_conflicts=True)


@router.post("/plan-bin/empty")
def empty_bin(data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    return once(db, user, request, data, lambda: plan_bin.empty(db, user, data),
                replay_conflicts=True)


@router.get("/plan-preview")
def plan_preview(
    warehouse: str, period: str, snapshot_id: str = "", ctx=Depends(context, scope="function")
):
    return review_workflow.creation(*ctx, warehouse, period, snapshot_id)


@plan_reads.get("/versions/{version_id}/responses")
def return_comparison(version_id: str, revision: int, ctx=Depends(context, scope="function")):
    return review_workflow.comparison(*ctx, version_id, revision)


@router.post("/batches")
def create_batch(data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    return once(
        db,
        user,
        request,
        data,
        lambda: plan_access.batch_json(db, plan_drafts.new_batch(db, user, data), user),
        on_replay=lambda: scope(user, data.get("warehouse")),
    )


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str, include_events: bool = True, ctx=Depends(context, scope="function")):
    db, user = ctx
    batch = plan_access.batch_access(db, user, batch_id)
    result = plan_access.batch_json(db, batch, user)
    review_reminders.add_nudge_status(db, user, [result])
    market = db.get(Warehouse, batch.warehouse).market
    result["market_name"] = MARKET_NAMES.get(market_key(market), market)
    versions = select(
        Version.id,
        Version.seq,
        Version.state,
        Version.created_at,
        Version.submitted_at,
        Version.finalized_at,
    )
    result["versions"] = [
        dict(row)
        for row in db.execute(
            versions.where(Version.batch_id == batch.id).order_by(Version.seq.desc())
        ).mappings()
    ]
    has_split = any(v["state"] == releases.SPLIT for v in result["versions"])
    result["can_change_country"] = has_role(user, "ADMIN") or (result["can_rename"] and not has_split)
    result["released_count"] = (
        db.scalar(
            select(func.sum(Audit.detail["released_count"].as_integer())).where(
                Audit.batch_id == batch.id, Audit.action == "退回修改"
            )
        )
        or 0
        if has_split
        else 0
    )
    counts = result["summary"]
    if batch.state == "APPROVED" and counts["total"] == counts.get("review_approved", 0) + counts.get(
        "review_exception", 0
    ):
        result["released_count"] += counts["total"]
    events = (
        select(Audit, User.name)
        .outerjoin(User, User.id == Audit.user_id)
        .where(Audit.batch_id == batch.id)
        .order_by(Audit.created_at.desc(), Audit.id.desc())
    )
    if not include_events:
        events = events.where(Audit.action == "退回修改").limit(1)
    result["events"] = (
        [
            {
                "action": a.action,
                "detail": {
                    k: v
                    for k, v in a.detail.items()
                    if k not in ("line_statuses", "handoff_rows", "handoff_notes")
                },
                "at": a.created_at,
                "actor": actor or "系统",
                "version_id": a.version_id,
            }
            for a, actor in db.execute(events)
        ]
        if include_events or batch.state == "RETURNED"
        else []
    )
    return result


@router.get("/batches/{batch_id}/workflow")
def batch_workflow(batch_id: str, ctx=Depends(context, scope="function")):
    from ..workflow_history import milestones

    db, user = ctx
    begin_report_snapshot(db)
    batch = plan_access.batch_access(db, user, batch_id)
    return {"items": milestones(db, batch)}


@plan_reads.get("/versions/{version_id}/overview")
def version_overview(
    version_id: str,
    scope: Literal["plan", "pending", "released", "progress"] = "plan",
    missing_page: int = Query(0, ge=0, le=1000000),
    ctx=Depends(context, scope="function"),
):
    db, user = ctx
    begin_report_snapshot(db)
    batch, version = plan_access.version_access(db, user, version_id, lock=False, reuse_rows=True)
    can_fill = bool(
        not plan_values.template_volumes() and missing_page and has_role(user, "REVIEWER") and snapshot_scope.shared_access(db, user)[1]
    )

    def summary(name):
        result = plan_overview.overview(db, batch, version, name, missing_page)
        result["can_fill"] = can_fill
        return result

    if scope == "progress":
        # Both figures must describe the same snapshot, even during final approval.
        return {name: summary(name) for name in ("pending", "released")}
    return summary(scope)


class MissingVolume(BaseModel):
    code: str = Field(min_length=1, max_length=255)
    unit_cm3: str = Field(min_length=1, max_length=64)


@router.post("/versions/{version_id}/missing-volume")
def fill_volume(
    version_id: str, data: MissingVolume, request: Request, ctx=Depends(context, scope="function")
):
    db, user = ctx
    role(user, "REVIEWER")
    snapshot_scope.authorize(db, user, EUROPE, write=True)
    batch, version = plan_access.version_access(db, user, version_id, lock=False)
    demand(not plan_values.template_volumes(), "请在计划 Excel 的「体积」表维护单件体积后重新导入", 409)
    key = part_volumes.material_key(data.code)
    demand(
        any(part_volumes.material_key(r["input"].get("material_code")) == key for r in version.items),
        "物料不在该版本中",
        404,
    )

    def save():
        amount = part_volumes.positive_volume(data.unit_cm3)
        demand(amount is not None, "请填写有效的正数单件体积")
        day = valuation_date(version)
        demand(not part_volumes.volumes_as_of(db, [key], day), "该物料已有体积，请刷新概览", 409)
        db.add(
            PartVolume(
                material_key=key, effective_on=day, unit_cm3=part_volumes.serial(amount), source="manual"
            )
        )
        try:
            db.flush()
        except IntegrityError:
            raise HTTPException(409, "该物料已有体积，请刷新概览") from None
        audit(
            db,
            user,
            "补录单件体积",
            batch.warehouse,
            batch.id,
            version.id,
            material_code=data.code,
            unit_cm3=part_volumes.serial(amount),
            effective_on=day.isoformat(),
        )
        return {"ok": True}

    return once(db, user, request, data.model_dump(), save, replay_conflicts=True)


@router.get("/batches/{batch_id}/release-summary")
def release_summary(batch_id: str, version_id: str = "", ctx=Depends(context, scope="function")):
    db, user = ctx
    begin_report_snapshot(db)
    batch = plan_access.batch_access(db, user, batch_id)
    return qr.release_overview(db, batch, version_id)


@router.get("/batches/{batch_id}/released.xlsx")
def released_materials(
    batch_id: str, lang: str = "zh", version_id: str = "", ctx=Depends(context, scope="function")
):
    db, user = ctx
    batch = plan_access.batch_access(db, user, batch_id)
    workbook, seq = releases.packing_workbook(db, batch, lang, version_id)
    suffix = f"V{seq}" if seq else "All"
    return Response(
        workbook,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="Released_{batch.number}_{suffix}.xlsx"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/batches/{batch_id}/copy")
def copy_batch(batch_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    old = plan_access.batch_access(db, user, batch_id)

    def do_copy():
        role(user, "PLANNER")
        _, v = plan_access.version_access(db, user, data.get("version_id", old.current_id))
        demand(v.batch_id == old.id, "请选择本计划的来源版本")
        if "revision" in data:
            demand(data["revision"] == v.revision, "来源计划已更新，请重新打开后复制", 409)
        source_rows, snapshot_id = v.items, v.snapshot_id
        if snapshot_id and not snapshot_scope.applicable(
            db, db.get(Snapshot, snapshot_id, options=[defer(Snapshot.items)]), old.warehouse
        ):
            # A frozen source may still point to the former country. Only copy declarations.
            from ..plans.calculation import active_rule
            source_rows = plan_market.draft_rows(source_rows, active_rule(db, old.warehouse), snapshot_id, None)
            snapshot_id = None
        new = plan_drafts.new_batch(
            db,
            user,
            {
                "warehouse": old.warehouse,
                "snapshot_id": snapshot_id,
                "title": data.get("title", old.title[:115] + " · 副本"),
                **{key: data[key] for key in ("replenishment_type", "plan_date") if key in data},
                "period": data.get("period", old.period),
            },
            copied_from={"source_number": old.number, "source_seq": v.seq, "source_version_id": v.id},
            source_rows=source_rows,
        )
        nv = db.get(Version, new.current_id)
        if "rule_id" in data:
            demand(nv.rule_id == data["rule_id"], "生效标准已更新，请刷新计划后重试", 409)
        return plan_access.batch_json(db, new, user)

    return once(db, user, request, data, do_copy)


@router.post("/batches/{batch_id}/void")
def void_batch(batch_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    batch = plan_access.batch_access(db, user, batch_id)
    ver = db.get(Version, batch.current_id)

    def do_void():
        plan_access.editable(user, batch, ver, data.get("revision"))
        reason = str(data.get("reason") or "").strip()
        demand(len(reason) <= 2000, "作废备注最多2000字")
        plan_undo.forget(db, ver.id)
        batch.state = "VOID"
        ver.state = "VOID"
        batch.updated_at = now()
        audit(
            db, user, "作废计划", batch.warehouse, batch.id, ver.id, reason=reason, material_rows=ver.items
        )
        return {"state": "VOID"}

    return once(db, user, request, data, do_void)
