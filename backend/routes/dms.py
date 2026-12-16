"""DMS material library, kept separate from warehouse rule versions."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy import func, or_, select

from .. import dms_library as library, snapshot_scope
from ..api_common import context, once
from ..auth import role
from ..db import begin_report_snapshot
from ..dms_source import read_source, unpack
from ..exceptions import demand
from ..markets import EUROPE
from ..models import DmsEdition, DmsItem
from ..part_volumes import dms_volume, material_key
from ..plans.access import read_projection
from ..transport import valuation_date

router = APIRouter()
PAGE = 30


def authorized(ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")
    snapshot_scope.authorize(db, user, EUROPE)
    return db, user


def upload(db, user, file, day):
    snapshot_scope.authorize(db, user, EUROPE, write=True)
    try:
        return read_source(file.file, file.filename or "", day)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/dms/preview")
def preview(file: UploadFile = File(...), effective_on: date | None = Form(None), ctx=Depends(authorized)):
    db, user = ctx
    source = upload(db, user, file, effective_on)
    return library.compare(db, source).preview()


@router.post("/dms/publish")
def publish(request: Request, file: UploadFile = File(...), effective_on: date = Form(...),
            token: str = Form(...), ctx=Depends(authorized)):
    db, user = ctx
    source = upload(db, user, file, effective_on)
    begin_report_snapshot(db, will_write=True)
    return once(
        db, user, request,
        dict(file=source.filename, digest=source.digest, day=effective_on.isoformat(), token=token),
        lambda: library.publish(db, user, library.compare(db, source), token),
        replay_conflicts=True,
    )


@router.get("/dms/editions")
def editions(ctx=Depends(authorized)):
    db, user = ctx
    query = select(DmsEdition).order_by(DmsEdition.revision.desc())
    return {"can_publish": snapshot_scope.shared_access(db, user)[1],
            "items": [library.edition_data(row) for row in db.scalars(query)]}


def require_edition(db, revision):
    edition = db.get(DmsEdition, revision) if revision else library.head(db)
    demand(edition, "未找到已发布的物料库版本", 404)
    return edition


@router.get("/dms/items")
def materials(revision: int | None = Query(None, ge=1), q: str = Query("", max_length=255),
              view: Literal["all", "added", "changed", "missing", "dangerous"] = "all",
              page: int = Query(1, ge=1), ctx=Depends(authorized)):
    db, _ = ctx
    begin_report_snapshot(db)
    rev = require_edition(db, revision).revision
    conditions = [library.visible(rev)]
    if view in ("added", "changed"):
        conditions.extend([DmsItem.revision == rev, DmsItem.added.is_(view == "added")])
    elif view == "missing":
        conditions.append(DmsItem.unit_cm3.is_(None))
    elif view == "dangerous":
        conditions.append(DmsItem.hazard == "是")
    key = material_key(q)
    if key:
        conditions.append(or_(
            DmsItem.material_key.contains(key, autoescape=True),
            func.lower(DmsItem.name).contains(key, autoescape=True),
            func.lower(DmsItem.series).contains(key, autoescape=True),
        ))
    query = select(DmsItem.code, DmsItem.name, DmsItem.series, DmsItem.grade, DmsItem.hazard,
                   DmsItem.unit_cm3, DmsItem.organizations, DmsItem.revision, DmsItem.added).where(*conditions)
    total = db.scalar(select(func.count()).select_from(DmsItem).where(*conditions))
    query = query.order_by(DmsItem.material_key).offset((page - 1) * PAGE).limit(PAGE)
    return {"revision": rev, "page_size": PAGE, "total": total, "items": db.execute(query).mappings().all()}


@router.get("/dms/item")
def item_detail(code: str = Query(..., min_length=1, max_length=255),
                revision: int | None = Query(None, ge=1), ctx=Depends(authorized)):
    db, _ = ctx
    begin_report_snapshot(db)
    rev = require_edition(db, revision).revision
    key = material_key(code)
    history = db.execute(
        select(DmsItem.revision, DmsEdition.effective_on, DmsEdition.filename, DmsEdition.published_by)
        .join(DmsEdition, DmsItem.revision == DmsEdition.revision)
        .where(DmsItem.material_key == key, DmsItem.revision <= rev)
        .order_by(DmsItem.revision.desc())
    ).mappings().all()
    demand(history, "该版本没有这项物料", 404)
    item = db.get(DmsItem, (key, history[0]["revision"]))
    before = db.get(DmsItem, (key, history[1]["revision"])) if len(history) > 1 else None
    records = unpack(item.payload)
    inferred = [bool(amount and origin == "dimensions") for amount, origin in map(dms_volume, records)]
    return dict(code=item.code, revision=item.revision, records=records, history=history,
                unit_cm3=item.unit_cm3, inferred=inferred,
                changes=library.changed_fields(before.payload, item.payload) if before else [])


@router.get("/versions/{version_id}/items/{row_id}/dms")
def plan_reference(version_id: str, row_id: str, ctx=Depends(context, scope="function")):
    db, user = ctx
    batch, version = read_projection(db, user, version_id, rows=True)
    demand(batch.warehouse in snapshot_scope.european_codes(db), "该仓库不在欧洲物料库范围", 403)
    row = next((r for r in version.items if r["id"] == row_id), None)
    demand(row, "物料行不存在", 404)
    day = valuation_date(version)
    edition = library.head(db, day)
    key = material_key(row["input"]["material_code"])
    item = db.scalar(select(DmsItem).where(DmsItem.material_key == key, library.visible(edition.revision))) if edition else None
    if not item:
        return {"matched": False, "as_of": day}
    fields = ("销售组织", "DMS备件名称", "适用车系", "ABC类别", "是否危险品", "最小包装数",
              "包装后重量", "是否永久停用", "不可运输方式")
    return dict(matched=True, revision=item.revision, as_of=day, unit_cm3=item.unit_cm3,
                effective_on=db.get(DmsEdition, item.revision).effective_on,
                records=[{k: r[k] for k in fields if r.get(k)} for r in unpack(item.payload)])
