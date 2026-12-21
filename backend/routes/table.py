"""Version table reads, on-demand rows, material details, filters and selection."""

import json
from collections import Counter

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import defer

from .. import (
    plan_undo,
    plan_visibility,
    review_ledger,
)
from .. import quantity_review as qr
from ..adapters import MAX_ROWS
from ..api_common import context
from ..db import (
    Batch,
    Snapshot,
    Version,
)
from ..exceptions import demand
from ..governance import apply_governance
from ..http_compression import PlanReadRoute
from ..jobs import FILES
from ..material_tags import TAG_ORDER
from ..plan_table import TABLE_WINDOW, table_page
from ..plans import access as plan_access
from ..plans.counts import version_counts
from ..return_feedback import project_rows
from ..plans import calculation as plan_calculation
from ..plans import review as plan_review
from ..review_columns import review_columns
from ..roles import has_role
from ..table_query import COLUMNS, column_choices, query_items, table_item
from ..version_rows import cached_rows, read_snapshot

router = APIRouter()
plan_reads = APIRouter(route_class=PlanReadRoute)


@router.get("/versions/{version_id}/review-head")
def review_head(version_id: str, ctx=Depends(context, scope="function")):
    db, user = ctx
    # An already open review tab can detect a handoff without reloading thousands of rows.
    row = db.execute(
        select(Version.revision, Batch.current_id, Batch.title, Batch.warehouse)
        .join(Batch, Batch.id == Version.batch_id)
        .where(Version.id == version_id, plan_visibility.visible_batch_filter(db, user))
    ).first()
    demand(row is not None, "没有该计划的访问权限", 403)
    # Renames deliberately preserve the line revision. A country correction
    # can also affect the header of a frozen historical round.
    return {"revision": row.revision, "current_id": row.current_id,
            "batch_title": row.title, "batch_warehouse": row.warehouse}


@router.get("/versions/{version_id}")
def get_version(
    version_id: str,
    q: str = "",
    filter: str = "all",
    page: int = 1,
    page_size: int = 30,
    column_filters: str = "{}",
    sort_key: str = "",
    sort_direction: str = "asc",
    include_batch_context: bool = False,
    table_view: bool = False,
    include_column_options: bool = True,
    ctx=Depends(context, scope="function"),
    window_size: int = 0,
    resume: bool = False,
):
    db, user = ctx
    batch, ver = plan_access.version_access(db, user, version_id, lock=False, reuse_rows=True)
    rule = plan_calculation.plan_rule(db, ver.rule_id)
    snap = db.get(Snapshot, ver.snapshot_id, options=[defer(Snapshot.items)]) if ver.snapshot_id else None
    latest_rule = plan_calculation.active_rule(db, batch.warehouse, header_only=True)
    snapshot = read_snapshot(db, ver)
    reviewer = plan_access.assignment(db, batch, ver)
    # Resolve the initial tab from this version, even if the queue has since changed.
    resumed = False
    if (
        resume
        and table_view
        and filter == "all"
        and not q
        and page == 1
        and column_filters in ({}, "{}", "")
        and not sort_key
        and ver.state in plan_access.ACTIVE_REVIEW_STATES
        and ver.id == batch.current_id
        and user.id != batch.owner
        and reviewer["reviewer_id"] == user.id
        and has_role(user, "REVIEWER")
    ):
        counts = version_counts(ver)
        resumed = 0 < counts.get("reviewed", 0) < counts["total"]
    return {
        **({"resumed": True} if resumed else {}),
        "id": ver.id,
        "seq": ver.seq,
        "revision": ver.revision,
        "state": ver.state,
        "batch_id": batch.id,
        "owner": batch.owner,
        **({"previous_owner": True} if ver.state in ("SUBMITTED", "IN_REVIEW") and
           user.id in plan_access.prior_owners(db, batch) else {}),
        **reviewer,
        "last_handoff": next(iter(review_ledger.transfers(db, batch, ver, latest=True)), None)
        if ver.state != "DRAFT" or ver.reviewer_id
        else None,
        **plan_undo.hints(db, user, batch, ver),
        **(
            {
                "batch_current_id": batch.current_id,
                "batch_title": batch.title,
                "batch_warehouse": batch.warehouse,
                "batch_state": batch.state,
                "batch_updated_at": batch.updated_at,
            }
            if include_batch_context
            else {}
        ),
        **table_page(
            user,
            ver,
            rule.package,
            q,
            "pending" if resumed else filter,
            page,
            page_size,
            column_filters,
            sort_key,
            sort_direction,
            table_view,
            include_column_options,
            window_size,
            snapshot=snapshot,
        ),
        "columns": review_columns(db, batch, ver, rule, snap, FILES, COLUMNS, snapshot),
        "snapshot": {
            "id": snap.id,
            "name": snap.name,
            "as_of": snap.as_of,
            "basis": snap.basis,
            "net_mode": snap.net_mode,
        }
        if snap
        else None,
        "rule": {
            "id": rule.id,
            "name": rule.name,
            "published_at": rule.published_at,
            "params": rule.package["params"],
            "model": rule.package.get("model", "0804"),
            "v3_revision": rule.package.get("v3_revision"),
            "v4_revision": rule.package.get("v4_revision"),
            "has_material_basis": bool(
                rule.package.get("master_data") or rule.package.get("target_policy")
            ),
        },
        "latest_rule_id": latest_rule.id,
        "latest_rule_name": latest_rule.name,
    }


def filter_items(items, q="", filter="all"):
    return query_items(items, q, filter)


@plan_reads.post("/versions/{version_id}/table")
def plan_table(
    version_id: str,
    column_filters: dict,
    q: str = "",
    filter: str = "all",
    page: int = 1,
    page_size: int = 30,
    sort_key: str = "",
    sort_direction: str = "asc",
    window_size: int = 0,
    ctx=Depends(context, scope="function"),
    resume: bool = False,
):
    # Checklist selections can contain thousands of material numbers. Keep them out of URLs.
    table = get_version(
        version_id,
        q,
        filter,
        page,
        page_size,
        column_filters,
        sort_key,
        sort_direction,
        include_batch_context=True,
        table_view=True,
        include_column_options=False,
        ctx=ctx,
        window_size=window_size,
        resume=resume,
    )
    # Compact cells are already JSON values. Keep serialization off the event loop.
    return JSONResponse(table)


class RowWindow(BaseModel):
    revision: int
    ids: list[str] = Field(min_length=1, max_length=TABLE_WINDOW)
    positions: list[int] | None = Field(default=None, max_length=TABLE_WINDOW)


@plan_reads.post("/versions/{version_id}/table-rows")
def table_rows(version_id: str, window: RowWindow, ctx=Depends(context, scope="function")):
    db, user = ctx
    batch, version = plan_access.read_projection(db, user, version_id, rows=False)
    demand(window.revision == version.revision, "计划已更新，请刷新", 409)
    legacy = False
    if batch.state == "RETURNED" and version.state == "DRAFT":
        counts = version.row_counts
        legacy = not counts or counts.get("rejected") or counts.get("return_marked")
    if window.positions is not None and not legacy and db.get_bind().dialect.name in ("mysql", "sqlite"):
        demand(
            len(window.positions) == len(window.ids) and all(0 <= p < MAX_ROWS for p in window.positions),
            "行位置无效",
        )
        snapshot = cached_rows(db, version)
        if snapshot is not None:
            demand(all(pos < len(snapshot) for pos in window.positions), "行位置与本版本不符")
            rows = [snapshot[pos] for pos in window.positions]
        else:
            # A cold worker extracts the small window without decoding the whole version.
            paths = [f"$[{pos}]" for pos in window.positions]
            record = db.execute(
                select(func.json_extract(Version.items, *paths)).where(
                    Version.id == version.id, Version.revision == window.revision
                )
            ).first()
            demand(record is not None, "计划已更新，请刷新", 409)
            value = record[0]
            if isinstance(value, (str, bytes, bytearray)):
                value = json.loads(value)
            rows = [value] if len(paths) == 1 else value
        demand(
            isinstance(rows, list)
            and [r.get("id") if isinstance(r, dict) else None for r in rows] == window.ids,
            "行位置与本版本不符",
        )
        if version.state != "DRAFT":
            from ..plans.quantities import project_submitted

            rows = project_submitted(version, rows)
        elif version.seq > 1 and any("quantity_revision" not in row for row in rows):
            from ..plans.quantities import restore_baselines

            rows = [dict(row) for row in rows]
            restore_baselines(version, rows)
    else:
        plan_access.reopen_legacy_rejections(batch, version)
        wanted = set(window.ids)
        indexed = {row["id"]: row for row in version.items if row["id"] in wanted}
        demand(len(indexed) == len(wanted), "所选记录不属于当前版本")
        rows = [indexed[id_] for id_ in window.ids]
    rows = project_rows(db, version, rows)
    package = plan_calculation.plan_rule(db, version.rule_id).package
    return JSONResponse({
        "revision": version.revision,
        "items": [table_item(row, version.state, True, package) for row in rows],
    })


@plan_reads.post("/versions/{version_id}/column-options/{column}")
def plan_column_options(
    version_id: str,
    column: str,
    column_filters: dict,
    q: str = "",
    filter: str = "all",
    ctx=Depends(context, scope="function"),
):
    db, user = ctx
    _, version = plan_access.read_projection(db, user, version_id, rows=True)
    # Choices contain only JSON primitives. Avoid recursively re-encoding every
    # field of up to 10,000 entries before writing the response.
    tags = Counter() if column == "material_name" else None
    needs_rule = column in ("material_name", "adjusted_decision") or any(
        key in column_filters for key in ("material_name", "adjusted_decision")
    )
    package = plan_calculation.plan_rule(db, version.rule_id).package if needs_rule else None
    result = {"options": column_choices(
        version.items, column, q, filter, column_filters, version.state, package=package, tag_counts=tags
    )}
    if tags is not None:
        order = dict.fromkeys([*TAG_ORDER, *sorted(t for t in tags if t), ""])
        result["tag_options"] = [{"value": t, "count": tags[t]} for t in order if t in tags]
    return JSONResponse(result)


@router.get("/versions/{version_id}/material-basis")
def material_basis(version_id: str, code: str, ctx=Depends(context, scope="function")):
    db, user = ctx
    _, version = plan_access.read_projection(db, user, version_id, rows=False)
    demand(0 < len(code.strip()) <= 120, "请输入有效物料号")
    _, basis = apply_governance({"material_code": code.strip()}, plan_calculation.plan_rule(db, version.rule_id).package)
    return {"code": code.strip(), "basis": basis}


@router.get("/versions/{version_id}/items/{row_id}")
def get_version_item(
    version_id: str, row_id: str, with_context: bool = False, ctx=Depends(context, scope="function")
):
    db, user = ctx
    _, version = plan_access.read_projection(db, user, version_id, rows=True)
    row = next((item for item in version.items if item["id"] == row_id), None)
    demand(row is not None, "本版本没有这条计划行", 404)
    rule = plan_calculation.plan_rule(db, version.rule_id)
    item = table_item(row, version.state, package=rule.package)
    if with_context:
        return {**item, "quantity_context": qr.line_context(db, version, row, rule)}
    return item


@router.post("/versions/{version_id}/items/{row_id}/adjusted-advice")
def adjusted_preview(version_id: str, row_id: str, data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    _, ver = plan_access.read_projection(db, user, version_id, rows=True)
    rule = plan_calculation.plan_rule(db, ver.rule_id)
    row = next((r for r in ver.items if r["id"] == row_id), None)
    demand(row is not None, "本版本没有这条计划行", 404)
    amount, air, advice, total = plan_review.preview_adjustments(
        row, rule, data.get("adjusted_plan"), data.get("adjusted_air")
    )
    details = qr.line_context(db, ver, row, rule)
    return {
        "adjusted_plan": amount,
        "adjusted_air": air,
        "order_total": total,
        "advice": advice,
        "impact": qr.trial_summary(row, amount, details["pack_cm3"], air),
    }


@plan_reads.get("/versions/{version_id}/selection")
def select_rows(
    version_id: str,
    q: str = "",
    filter: str = "all",
    column_filters: str = "{}",
    sort_key: str = "",
    sort_direction: str = "asc",
    ctx=Depends(context, scope="function"),
):
    db, user = ctx
    _, ver = plan_access.read_projection(db, user, version_id, rows=True)
    return JSONResponse(
        {
            "ids": [
                r["id"]
                for r in query_items(
                    ver.items,
                    q,
                    filter,
                    column_filters,
                    sort_key,
                    sort_direction,
                    reviewing=has_role(user, "REVIEWER") and ver.state in ("SUBMITTED", "IN_REVIEW"),
                    version_state=ver.state,
                    package=plan_calculation.plan_rule(db, ver.rule_id).package
                    if sort_key == "adjusted_decision" or any(k in column_filters for k in ("material_name", "adjusted_decision"))
                    else None,
                    snapshot=read_snapshot(db, ver),
                )
            ]
        }
    )


@plan_reads.post("/versions/{version_id}/selection")
def plan_table_selection(
    version_id: str,
    column_filters: dict,
    q: str = "",
    filter: str = "all",
    sort_key: str = "",
    sort_direction: str = "asc",
    ctx=Depends(context, scope="function"),
):
    return select_rows(version_id, q, filter, column_filters, sort_key, sort_direction, ctx)
