"""Build the lightweight page shared by initial reads and command receipts."""

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError

from . import plan_undo, review_workflow
from .adapters import MAX_ROWS
from .plans import access as plan_access
from .plans.calculation import plan_rule
from .plans import counts as plan_counts
from .roles import has_role
from .return_feedback import note, project_rows
from .table_query import COLUMNS, query_items, review_group_progress, table_item
from .version_rows import RowSnapshot

TABLE_WINDOW = 64


def _positions(items):
    return {row["id"]: i for i, row in enumerate(items)}


def _feedback_counts(rows):
    history = current = 0
    for row in rows:
        history += bool(row.get("return_feedback"))
        d = row.get("decision") or {}
        if d.get("status") in ("REJECTED", "RETURNED") and note(d):
            current += 1
    return {"history": history, "rejection_notes": current}


def table_page(
    user,
    ver,
    package,
    q,
    filter,
    page,
    page_size,
    column_filters,
    sort_key,
    sort_direction,
    table_view,
    include_column_options,
    window_size,
    snapshot=None,
):
    snapshot = snapshot or RowSnapshot(ver.items)
    items = snapshot.rows
    facets = {key: set() for key, _, kind in COLUMNS if kind == "enum"} if include_column_options else {}
    rows = query_items(
        items,
        q,
        filter,
        column_filters,
        sort_key,
        sort_direction,
        reviewing=has_role(user, "REVIEWER") and ver.state in ("SUBMITTED", "IN_REVIEW"),
        version_state=ver.state,
        facets=facets,
        package=package,
        snapshot=snapshot,
    )
    groups = {}
    if ver.state in ("SUBMITTED", "IN_REVIEW"):
        candidates = items
        if q or column_filters not in ({}, "{}", ""):
            candidates = (
                rows
                if filter == "all"
                else query_items(
                    items, q, "all", column_filters, version_state=ver.state, snapshot=snapshot, package=package
                )
            )
        groups = (
            snapshot.project(review_group_progress)
            if candidates is items
            else review_group_progress(candidates)
        )
    page_size = max(1, min(page_size, MAX_ROWS))
    page = max(page, 1)
    page_rows = rows[(page - 1) * page_size : page * page_size]
    window = min(max(window_size, 0), TABLE_WINDOW)
    result = {
        "page": page,
        "page_size": page_size,
        "total": len(rows),
        "summary": plan_counts.version_counts(ver),
        "feedback_counts": snapshot.project(_feedback_counts),
        "review_groups": groups,
        "handoff": snapshot.project(review_workflow.handoff) if groups else None,
        "column_options": {key: sorted(values) for key, values in facets.items()},
    }
    if window and len(page_rows) > window:
        result["page_ids"] = [row["id"] for row in page_rows]
        positions = snapshot.project(_positions)
        result["page_positions"] = [positions[id_] for id_ in result["page_ids"]]
        page_rows = page_rows[:window]
    result["items"] = [table_item(row, ver.state, table_view, package) for row in page_rows]
    return result


class ReviewTableView(BaseModel):
    q: str = ""
    filter: str = "all"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=15, ge=1, le=MAX_ROWS)
    column_filters: dict = Field(default_factory=dict)
    sort_key: str = ""
    sort_direction: str = "asc"


def requested_table(data):
    try:
        return ReviewTableView.model_validate(data["table_view"]) if "table_view" in data else None
    except ValidationError:
        raise HTTPException(422, "表格范围无效")


def table_receipt(db, user, current, view, receipt):
    # Project the table in the same transaction as the edit. A concurrent
    # update cannot slip in between the receipt and its displayed quantities.
    batch, version = current
    page = table_page(
        user,
        version,
        plan_rule(db, version.rule_id).package,
        **view.model_dump(),
        table_view=True,
        include_column_options=False,
        window_size=TABLE_WINDOW,
        snapshot=RowSnapshot(project_rows(db, version, version.items)),
    )
    return {
        **receipt,
        "table": {
            **page,
            "id": version.id,
            "revision": version.revision,
            "state": version.state,
            "batch_current_id": batch.current_id,
            "batch_title": batch.title,
            "batch_warehouse": batch.warehouse,
            "batch_state": batch.state,
            "batch_updated_at": batch.updated_at,
            **plan_access.assignment(db, batch, version),
            **plan_undo.hints(db, user, batch, version),
        },
    }
