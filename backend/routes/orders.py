"""Read pending quantities and register purchases made outside this application."""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .. import orders
from ..api_common import context, once
from ..db import Batch, Warehouse, begin_report_snapshot
from ..exceptions import demand
from ..http_compression import PlanReadRoute
from ..plan_visibility import TRASHED
from ..plans.access import batch_access

router = APIRouter(route_class=PlanReadRoute)
Amount = Annotated[str, Field(pattern=r"^[0-9]{1,13}([.][0-9]{1,12})?$")]


class Allocation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=255)
    erp_line: str = Field(default="", max_length=50)
    sea: Amount
    air: Amount


class OrderChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version_id: str = Field(min_length=1, max_length=255)
    revision: int = Field(strict=True, ge=0)
    kind: Literal["record", "undo", "verify"]
    order_date: date | None = None
    offset_minutes: int = Field(default=0, ge=-720, le=840)
    reference: str = Field(default="", max_length=100)
    note: str = Field(default="", max_length=200)
    lines: list[Allocation] = Field(default_factory=list, max_length=10000)
    record_id: str = Field(default="", max_length=255)
    confirm_remaining: bool = Field(default=False, strict=True)
    confirm_duplicate: bool = Field(default=False, strict=True)


@router.get("/batches/{batch_id}/orders")
def status(batch_id: str, version_id: str = "", ctx=Depends(context, scope="function")):
    db, user = ctx
    begin_report_snapshot(db)
    return orders.detail(db, batch_access(db, user, batch_id), user, version_id)


@router.get("/batches/{batch_id}/pending.xlsx")
def pending(batch_id: str, stamp: str, version_id: str = "", lang: str = "zh",
            ctx=Depends(context, scope="function")):
    db, user = ctx
    begin_report_snapshot(db)
    batch = batch_access(db, user, batch_id)
    content, scope = orders.pending_excel(db, batch, stamp, version_id, lang)
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="Pending_{batch.number}_{scope}_{stamp[:8]}.xlsx"',
                             "Cache-Control": "no-store"})


@router.post("/batches/{batch_id}/orders")
def register(batch_id: str, data: OrderChange, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    begin_report_snapshot(db, will_write=True)
    # Same PO may be recorded from two plans at once. Lock in warehouse, batch, round order.
    visible = batch_access(db, user, batch_id)
    db.scalar(select(Warehouse.code).where(Warehouse.code==visible.warehouse).with_for_update())
    batch = db.scalar(select(Batch).where(Batch.id == batch_id).with_for_update()
                      .execution_options(populate_existing=True))
    demand(batch and batch.state != TRASHED, "计划不存在或已移入回收站", 404)
    batch_access(db, user, batch_id)
    return once(db, user, request, data.model_dump(mode="json"),
                lambda: orders.change(db, user, batch, data), replay_conflicts=True)
