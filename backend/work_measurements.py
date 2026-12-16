"""Small, scoped write endpoints for review feedback and post-release evidence."""

from datetime import date, datetime, timezone
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, UploadFile, Form
from pydantic import ValidationError
from .observation_sheet import read_sheet
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import case, select, or_

from . import releases
from .api_common import context
from .auth import role, scope
from .db import Audit, Batch, Version, Warehouse, begin_report_snapshot, audit
from .exceptions import demand
from .material_capture import material_key
from .models import ReleaseObservation, ReviewVisit
from .plan_visibility import visible_batch_filter
from .usage import upsert

router = APIRouter()
Count = Annotated[int, Field(strict=True, ge=0, le=2_000_000_000)]


class Counters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actions: Count = 0
    details: Count = 0
    reopens: Count = 0
    searches: Count = 0
    empty: Count = 0
    switches: Count = 0
    revisits: Count = 0
    scroll: Count = 0
    undo: Count = 0
    redo: Count = 0
    focus: Count = 0
    shortcuts: Count = 0
    saves: Count = 0
    failed: Count = 0
    response_ms: Count = 0
    active_ms: Count = 0
    bulk_ms: Count = 0
    bulk_rows: Count = 0
    quick_ms: Count = 0
    quick_rows: Count = 0
    exit: Count = 0
    completed: Count = 0
    started: Count = 0
    trials: Count = 0

    @model_validator(mode="after")
    def subsets(self):
        if (
            self.failed > self.saves
            or self.reopens > self.details
            or self.empty > self.searches
            or self.revisits > self.switches
            or self.exit + self.completed > 1
        ):
            raise ValueError("inconsistent review counts")
        return self


class Visit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    visit: str = Field(pattern=r"^[0-9a-f]{32}$")
    build: int = Field(strict=True, ge=1, le=999999)
    sequence: int = Field(strict=True, ge=1, le=2_000_000_000)
    totals: Counters


@router.post("/work-records/visits/{version_id}")
def record_visit(version_id: str, body: Visit, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")
    # A final snapshot may arrive just after sign-off. Never fetch the whole sheet for this.
    visible = (
        select(Version.id)
        .join(Batch, Version.batch_id == Batch.id)
        .where(
            Version.id == version_id,
            Version.submitted_at.is_not(None),
            or_(
                Version.reviewer_id == user.id,
                select(1)
                .where(
                    Audit.version_id == Version.id,
                    Audit.user_id == user.id,
                    Audit.action.in_(("转交复审", "保存行复审", "取消复审")),
                )
                .correlate(Version)
                .exists(),
            ),
            visible_batch_filter(db, user),
        )
    )
    demand(db.scalar(visible), "无权记录该复审", 403)
    key = sha256(f"{version_id}:{body.build}:{body.visit}".encode()).hexdigest()
    values = dict(
        id=key,
        version_id=version_id,
        day=datetime.now(timezone.utc).date(),
        build=body.build,
        sequence=body.sequence,
        totals=body.totals.model_dump(exclude_defaults=True),
    )

    # Newer cumulative counters replace older ones. MySQL assigns from left to right.
    def advance(incoming, mysql):
        return {
            field: case(
                (incoming.sequence > ReviewVisit.sequence, incoming[field]),
                else_=getattr(ReviewVisit, field),
            )
            for field in ("totals", "sequence")
        }

    upsert(db, ReviewVisit, values, advance)
    return {"ok": True}


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    number: str = Field(min_length=1, max_length=255)
    seq: int = Field(strict=True, ge=1)
    warehouse: str = Field(min_length=1, max_length=255)
    code: str = Field(min_length=1, max_length=255)
    start: date
    end: date
    sales: Count
    stock: Count
    demand: Count
    filled: Count


class Import(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[Observation] = Field(min_length=1, max_length=5000)
    replace: bool = False


@router.post("/work-records/observations")
def observe(body: Import, ctx=Depends(context, scope="function")):
    return apply_rows(body, ctx)


@router.post("/work-records/observations/file")
def upload(file: UploadFile, replace: bool = Form(False), ctx=Depends(context, scope="function")):
    role(ctx[1], "ADMIN")
    records = []
    positions = []
    for pos, row in read_sheet(file):
        demand(len(records) < 5000, "每次最多导入 5000 行已填写的记录")
        try:
            records.append(Observation.model_validate(row))
        except ValidationError as exc:
            raise HTTPException(422, f"第 {pos} 行 · 请填完整日期和四项非负整数，使用数值而非公式") from exc
        positions.append(pos)
    demand(records, "未找到已填写的观察结果")
    return apply_rows(Import(rows=records, replace=replace), ctx, positions)


def apply_rows(body, ctx, positions=None):
    db, user = ctx
    role(user, "ADMIN")
    begin_report_snapshot(db, will_write=True)
    warehouses = sorted({r.warehouse for r in body.rows})
    for warehouse in warehouses:
        scope(user, warehouse)
    # Serialize imports per warehouse, including simultaneous imports of different plans.
    db.execute(
        select(Warehouse.code)
        .where(Warehouse.code.in_(warehouses))
        .order_by(Warehouse.code)
        .with_for_update()
    ).all()
    today = datetime.now(timezone.utc).date()
    seen = set()
    versions = {}
    changed = 0
    for i, r in enumerate(body.rows, 2):
        prefix = f"第 {positions[i - 2] if positions else i} 行 · "
        demand(r.start <= r.end <= today and r.filled <= r.demand, prefix + "请核对日期范围和满足数量")
        key = (r.number, r.seq, r.warehouse)
        if key not in versions:
            pair = db.execute(
                select(Version, Batch.current_id)
                .join(Batch, Version.batch_id == Batch.id)
                .where(
                    Batch.number == r.number,
                    Batch.warehouse == r.warehouse,
                    Version.seq == r.seq,
                    visible_batch_filter(db, user),
                )
            ).first()
            demand(
                pair and releases.round_can_release(*pair) and pair[0].finalized_at,
                prefix + "请核对已放行的计划与版本",
            )
            v = pair[0]
            versions[key] = (
                v.id,
                date.fromisoformat(v.finalized_at[:10]),
                {
                    material_key(row["input"]["material_code"]): row["id"]
                    for row in v.items
                    if releases.status(row) in releases.APPROVED
                },
            )
        version, release, lines = versions[key]
        sku = material_key(r.code)
        demand(sku in lines and r.start > release, prefix + "物料未放行或观察期未从放行次日以后开始")
        identity = (version, lines[sku])
        demand(identity not in seen, prefix + "同一放行行只填一个观察期")
        seen.add(identity)
        old = db.get(ReleaseObservation, identity)
        values = r.model_dump(include={"start", "end", "sales", "stock", "demand", "filled"})
        if old and all(getattr(old, k) == v for k, v in values.items()):
            continue
        demand(not old or body.replace, prefix + "已有记录，请确认覆盖后再导入", 409)
        conflict = select(ReleaseObservation.row_id).where(
            ReleaseObservation.warehouse == r.warehouse,
            ReleaseObservation.sku == sku,
            ReleaseObservation.version_id != version,
            ReleaseObservation.start <= r.end,
            ReleaseObservation.end >= r.start,
        )
        demand(db.scalar(conflict) is None, prefix + "同仓同物料与其他计划的观察期重叠")
        if old:
            for k, v in values.items():
                setattr(old, k, v)
        else:
            db.add(
                ReleaseObservation(
                    version_id=version, row_id=lines[sku], warehouse=r.warehouse, sku=sku, **values
                )
            )
        db.flush()
        changed += 1
    if changed:
        audit(db, user, "导入放行跟踪", count=changed, replaced=body.replace)
    return dict(changed=changed, total=len(seen))
