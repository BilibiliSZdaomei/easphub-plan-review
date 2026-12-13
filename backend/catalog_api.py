import hashlib
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .adapters import MAX_BYTES, MAX_ROWS
from .api_common import context, once
from .auth import role
from .catalog_store import (
    CATALOG_NAMES,
    checked_values,
    export_sheet,
    initialized_sheets,
    matching_rows,
    parse_sheet,
    reconcile,
    save_sheet,
    sheet_data,
)
from .db import Audit, CatalogDraft, Rule, RuleCatalog, audit, uid
from .exceptions import demand
from .rule_policy import editable_scope, rule_access
from .rules import fingerprint, is_v3_1130

router = APIRouter()


def catalog_rule(db, user, rule_id, kind=None, *, write=False, revision=None):
    role(user, "REVIEWER")
    rule = rule_access(db, user, rule_id)
    demand(is_v3_1130(rule.package), "该标准尚未启用 1130 分类清单")
    if kind is not None:
        demand(kind in CATALOG_NAMES, "清单不存在", 404)
    if write:
        editable_scope(db, user, rule.scope, rule.scope_code)
        draft = db.scalar(select(CatalogDraft).where(CatalogDraft.draft_id == rule.id))
        demand(rule.state == "DRAFT" and draft is not None, "请先打开分类清单草稿", 409)
        source = db.get(Rule, draft.source_id)
        demand(
            source is not None and source.active and source.state == "PUBLISHED",
            "基础标准已更新，请打开现行分类清单",
            409,
        )
        if revision is not None:
            demand(type(revision) is int and revision == rule.revision, "清单已更新，请刷新", 409)
    return rule


@router.get("/catalogs/{rule_id}")
def catalog_summary(rule_id: str, ctx=Depends(context, scope="function")):
    db, user = ctx
    rule = catalog_rule(db, user, rule_id)
    can_edit = True
    try:
        editable_scope(db, user, rule.scope, rule.scope_code)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        can_edit = False
    counts = dict.fromkeys(CATALOG_NAMES, 0)
    for sheet in db.scalars(select(RuleCatalog).where(RuleCatalog.rule_id == rule.id)):
        counts[sheet.kind] = len(sheet.rows)
    return {
        "rule_id": rule.id,
        "revision": rule.revision,
        "counts": counts,
        "initialized": sorted(initialized_sheets(db, rule.id)),
        "can_edit": can_edit,
    }


@router.get("/catalogs/{rule_id}/{kind}")
def catalog_page(
    rule_id: str,
    kind: str,
    q: str = Query("", max_length=200),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    anchor_id: str = Query("", max_length=64),
    ctx=Depends(context, scope="function"),
):
    db, user = ctx
    rule = catalog_rule(db, user, rule_id, kind)
    columns, rows = sheet_data(db, rule.id, kind)
    matches = matching_rows(rows, q)
    if anchor_id:
        position = next((i for i, row in enumerate(matches) if row["id"] == anchor_id), None)
        if position is not None:
            page = position // page_size + 1
    start = (page - 1) * page_size
    return {
        "rule_id": rule.id,
        "kind": kind,
        "revision": rule.revision,
        "columns": columns,
        "rows": matches[start : start + page_size],
        "total": len(rows),
        "matched": len(matches),
        "page": page,
        "page_size": page_size,
    }


@router.get("/catalogs/{rule_id}/{kind}/export.xlsx")
def download_catalog(
    rule_id: str,
    kind: str,
    q: str = Query("", max_length=200),
    revision: int | None = Query(None, ge=1),
    ctx=Depends(context, scope="function"),
):
    db, user = ctx
    rule = catalog_rule(db, user, rule_id, kind)
    columns, rows = sheet_data(db, rule.id, kind)
    if revision is not None:
        current = db.scalar(select(Rule.revision).where(Rule.id == rule.id))
        demand(current == revision, "清单已更新，请刷新后重试", 409)
    filename = CATALOG_NAMES[kind] + ("-搜索结果" if q.strip() else "") + ".xlsx"
    return Response(
        export_sheet(kind, columns, matching_rows(rows, q)),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename)},
    )


def persist(db, user, rule, kind, columns, rows, action, **details):
    rule.proof = None
    rule.revision += 1
    # Guard the entire change (including raw columns which may have no effect on matching)
    # before replacing the sheet. SQLAlchemy checks the previously loaded rule revision.
    db.flush()
    # A regular rule publication can retire this source during a long file import.
    # Lock the source after the draft, in the same order used by catalog publication.
    active_source = db.scalar(
        select(Rule.id)
        .join(CatalogDraft, CatalogDraft.source_id == Rule.id)
        .where(CatalogDraft.draft_id == rule.id, Rule.state == "PUBLISHED", Rule.active.is_(True))
        .with_for_update()
    )
    demand(active_source is not None, "基础标准已更新，请打开现行分类清单", 409)
    save_sheet(db, rule.id, kind, columns, rows)
    audit(db, user, action, rule_id=rule.id, catalog=kind, revision=rule.revision, **details)
    db.flush()
    return {"revision": rule.revision, "total": len(rows)}


def edited_rule(ctx, rule_id, kind, data):
    demand(type(data.get("revision")) is int, "请先刷新清单", 409)
    return catalog_rule(*ctx, rule_id, kind, write=True, revision=data["revision"])


def valid_values(kind, columns, values):
    try:
        return checked_values(kind, columns, values)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/catalogs/{rule_id}/{kind}/rows")
def add_row(rule_id: str, kind: str, data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    rule = edited_rule(ctx, rule_id, kind, data)
    columns, rows = sheet_data(db, rule.id, kind)
    demand(len(rows) < MAX_ROWS, "清单最多支持 10000 行")
    row = {"id": uid(), "values": valid_values(kind, columns, data.get("values"))}
    result = persist(db, user, rule, kind, columns, [*rows, row], "新增分类清单行", row_id=row["id"])
    return {**result, "row": row}


def row_index(rows, row_id):
    for i, row in enumerate(rows):
        if row["id"] == row_id:
            return i
    raise HTTPException(404, "清单行不存在")


@router.patch("/catalogs/{rule_id}/{kind}/rows/{row_id}")
def edit_row(rule_id: str, kind: str, row_id: str, data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    rule = edited_rule(ctx, rule_id, kind, data)
    columns, rows = sheet_data(db, rule.id, kind)
    i = row_index(rows, row_id)
    demand(isinstance(data.get("values"), dict), "请填写清单行")
    values = valid_values(kind, columns, {**rows[i]["values"], **data["values"]})
    row = {"id": row_id, "values": values}
    if row == rows[i]:
        return {"revision": rule.revision, "total": len(rows), "row": row}
    updated = list(rows)
    updated[i] = row
    result = persist(db, user, rule, kind, columns, updated, "修改分类清单行", row_id=row_id)
    return {**result, "row": row}


@router.delete("/catalogs/{rule_id}/{kind}/rows/{row_id}")
def delete_row(rule_id: str, kind: str, row_id: str, data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    rule = edited_rule(ctx, rule_id, kind, data)
    columns, rows = sheet_data(db, rule.id, kind)
    i = row_index(rows, row_id)
    return persist(db, user, rule, kind, columns, rows[:i] + rows[i + 1 :], "删除分类清单行", row_id=row_id)


@router.delete("/catalogs/{rule_id}/{kind}/rows")
def clear_sheet(
    rule_id: str, kind: str, data: dict, request: Request, ctx=Depends(context, scope="function")
):
    db, user = ctx
    rule = catalog_rule(db, user, rule_id, kind)
    editable_scope(db, user, rule.scope, rule.scope_code)

    def clear():
        draft = edited_rule(ctx, rule_id, kind, data)
        columns, rows = sheet_data(db, draft.id, kind)
        if not rows and db.get(RuleCatalog, (draft.id, kind)) is not None:
            return {"revision": draft.revision, "total": 0}
        return persist(db, user, draft, kind, columns, [], "清空分类清单", removed=len(rows))

    return once(db, user, request, data, clear, replay_conflicts=True)


def uploaded(file, kind):
    demand(Path(file.filename or "").suffix.lower() == ".xlsx", "请选择 .xlsx 工作簿")
    blob = file.file.read(MAX_BYTES + 1)
    try:
        columns, values = parse_sheet(blob, kind)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return hashlib.sha256(blob).hexdigest(), columns, values


def receipt_id(user, rule, kind, sha256):
    return fingerprint(["catalog-preview", user.id, rule.id, rule.revision, kind, sha256])[:32]


@router.post("/catalogs/{rule_id}/{kind}/import/preview")
def preview_import(
    rule_id: str, kind: str, file: UploadFile = File(...), ctx=Depends(context, scope="function")
):
    db, user = ctx
    rule = catalog_rule(db, user, rule_id, kind, write=True)
    digest, columns, values = uploaded(file, kind)
    _, old = sheet_data(db, rule.id, kind)
    _, diff = reconcile(kind, old, values, include_details=True)
    ident = receipt_id(user, rule, kind, digest)
    if db.get(Audit, ident) is None:
        try:
            with db.begin_nested():
                db.add(
                    Audit(
                        id=ident,
                        user_id=user.id,
                        action="预览清单导入",
                        detail={
                            "rule_id": rule.id,
                            "catalog": kind,
                            "revision": rule.revision,
                            "sha256": digest,
                            "total": len(values),
                        },
                    )
                )
                db.flush()
        except IntegrityError:
            if db.get(Audit, ident) is None:
                raise
    return {**diff, "revision": rule.revision, "sha256": digest, "columns": columns}


@router.post("/catalogs/{rule_id}/{kind}/import")
def apply_import(
    rule_id: str,
    kind: str,
    file: UploadFile = File(...),
    revision: int = Form(...),
    sha256: str = Form(...),
    ctx=Depends(context, scope="function"),
):
    db, user = ctx
    rule = catalog_rule(db, user, rule_id, kind, write=True, revision=revision)
    digest, columns, values = uploaded(file, kind)
    demand(
        digest == sha256 and db.get(Audit, receipt_id(user, rule, kind, digest)) is not None,
        "文件或草稿已变更，请重新预览",
        409,
    )
    _, old = sheet_data(db, rule.id, kind)
    rows, diff = reconcile(kind, old, values)
    return persist(
        db,
        user,
        rule,
        kind,
        columns,
        rows,
        "导入分类清单",
        sha256=digest,
        added=diff["added"],
        updated=diff["updated"],
        removed=diff["removed"],
    )
