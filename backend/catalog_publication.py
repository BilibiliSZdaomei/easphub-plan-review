"""Prepare and publish catalog-only revisions without changing a plan's pinned standard."""

from collections import Counter
from copy import deepcopy
from itertools import islice
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from .api_common import context, once
from .auth import role
from .catalog_data import compile_catalog_keywords
from .catalog_store import CATALOG_NAMES, change_detail, clone_sheets, row_changes, sheet_data
from .db import CatalogDraft, Rule, RuleCatalog, Snapshot, Warehouse, audit, now, uid
from .exceptions import demand
from .keyword_sources import classification_impact
from .markets import applies_to, ordered_warehouses
from .plans.calculation import active_rule
from .rule_policy import delete_rule_version, editable_scope, rule_access, rule_json
from .rules import fingerprint, is_v3_1130, validate_package

router = APIRouter()


def managed_rule(db, user, rule_id):
    role(user, "REVIEWER")
    rule = rule_access(db, user, rule_id)
    editable_scope(db, user, rule.scope, rule.scope_code)
    demand(is_v3_1130(rule.package), "请选择 1130 或更新的分类标准")
    return rule


@router.post("/catalogs/{rule_id}/draft")
def open_draft(rule_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    managed_rule(db, user, rule_id)

    def create():
        source = db.scalar(
            select(Rule).where(Rule.id == rule_id).with_for_update().execution_options(populate_existing=True)
        )
        demand(
            source is not None and source.active and source.state == "PUBLISHED",
            "现行标准已更新，请打开最新清单",
            409,
        )
        link = db.get(CatalogDraft, source.id)
        if link:
            return rule_json(db.get(Rule, link.draft_id))
        draft = Rule(
            id=uid(),
            name=source.name,
            scope=source.scope,
            scope_code=source.scope_code,
            package=deepcopy(source.package),
            creator=user.id,
            note="分类清单维护",
        )
        db.add(draft)
        db.flush()
        clone_sheets(db, source.id, draft.id)
        db.add(CatalogDraft(source_id=source.id, draft_id=draft.id))
        audit(db, user, "创建分类清单草稿", rule_id=draft.id, source=source.id)
        db.flush()
        return rule_json(draft)

    return once(db, user, request, data, create, replay_conflicts=True)


@router.delete("/catalogs/{rule_id}/draft")
def discard_draft(rule_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    return delete_rule_version(rule_id, data, request, ctx, catalog=True)


def sheet_changes(before, after):
    old, new = before.rows if before else [], after.rows if after else []
    counts = Counter(action for action, _, _, _ in row_changes(old, new))
    return {
        "before": len(old),
        "after": len(new),
        "updated": counts["updated"],
        "added": counts["added"],
        "removed": counts["removed"],
    }


def draft_basis(db, draft, revision, *, lock=False):
    demand(draft is not None, "清单草稿已删除，请刷新后重试", 409)
    link = db.scalar(select(CatalogDraft).where(CatalogDraft.draft_id == draft.id))
    demand(
        link is not None and draft.state == "DRAFT" and draft.revision == revision,
        "清单已更新，请刷新后重试",
        409,
    )
    base = db.get(Rule, link.source_id, with_for_update=lock, populate_existing=lock)
    demand(
        base is not None and base.active and base.state == "PUBLISHED",
        "基础标准已更新，请从现行版本维护清单",
        409,
    )
    return link, base


def build_preview(db, draft, base, *, lock=False):
    def load(rule_id):
        return {s.kind: s for s in db.scalars(select(RuleCatalog).where(RuleCatalog.rule_id == rule_id))}

    def values(tables):
        return {kind: [row["values"] for row in sheet.rows] for kind, sheet in tables.items()}

    previous, current = load(base.id), load(draft.id)
    complete = CATALOG_NAMES.keys() <= current.keys()
    package = deepcopy(base.package)
    if complete:
        package["keywords"] = compile_catalog_keywords(
            values(current),
            base.package["keywords"],
            previous_catalogs=values(previous) if previous else None,
        )
    errors = validate_package(package)
    demand(not errors, {"message": "分类清单无法用于计算", "issues": errors})
    sheets = {k: sheet_changes(previous.get(k), current.get(k)) for k in CATALOG_NAMES}
    different = (
        previous.keys() != current.keys()
        or any(previous[k].columns != current[k].columns for k in previous.keys() & current.keys())
        or any(s["added"] or s["removed"] or s["updated"] for s in sheets.values())
    )
    warehouses = [
        w.code
        for w in ordered_warehouses(db.scalars(select(Warehouse)))
        if applies_to(base.scope, base.scope_code, w) and active_rule(db, w.code, lock=lock).id == base.id
    ]
    from .snapshot_scope import european_codes

    european = european_codes(db)
    samples, snapshot_ids = [], []
    for code in warehouses:
        snapshot = db.scalar(
            select(Snapshot)
            .where(Snapshot.warehouse == code)
            .order_by(Snapshot.as_of.desc(), Snapshot.created_at.desc(), Snapshot.id.desc())
            .limit(1)
        )
        if not snapshot and code in european:
            snapshot = db.scalar(
                select(Snapshot)
                .where(Snapshot.warehouse.is_(None))
                .order_by(Snapshot.as_of.desc(), Snapshot.created_at.desc(), Snapshot.id.desc())
                .limit(1)
            )
        if snapshot and snapshot.id not in snapshot_ids:
            samples.extend(snapshot.items)
            snapshot_ids.append(snapshot.id)
    impact = classification_impact(samples, base.package, package["keywords"])
    token = fingerprint([base.id, base.revision, draft.id, draft.revision, warehouses, snapshot_ids, package])
    return package, {
        "revision": draft.revision,
        "sheets": sheets,
        "rows": impact["total"],
        "changed": impact["changed"],
        "examples": impact["examples"],
        "warehouses": warehouses,
        "can_publish": bool(complete and different),
        "missing_sheets": sorted(CATALOG_NAMES.keys() - current.keys()),
        "preview_token": token,
    }


@router.post("/catalogs/{rule_id}/impact")
def preview_catalog(rule_id: str, data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    draft = managed_rule(db, user, rule_id)
    _, base = draft_basis(db, draft, data.get("revision"))
    from .rule_coverage import coverage

    package, preview = build_preview(db, draft, base)
    preview["coverage"] = coverage(db, user, base, package)
    return preview


@router.get("/catalogs/{rule_id}/impact/{kind}")
def impact_rows(
    rule_id: str,
    kind: str,
    change: Literal["added", "updated", "removed"],
    revision: int = Query(ge=1),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    ctx=Depends(context, scope="function"),
):
    db, user = ctx
    draft = managed_rule(db, user, rule_id)
    demand(kind in CATALOG_NAMES, "清单不存在", 404)
    _, base = draft_basis(db, draft, revision)
    _, before = sheet_data(db, base.id, kind)
    _, after = sheet_data(db, draft.id, kind)
    current = db.scalar(select(Rule.revision).where(Rule.id == draft.id))
    demand(current == revision, "清单已更新，请刷新后重试", 409)
    records = (
        change_detail(kind, line, row, fields)
        for action, line, row, fields in row_changes(before, after)
        if action == change
    )
    start = (page - 1) * page_size
    return {"rows": list(islice(records, start, start + page_size)), "page": page, "revision": revision}


@router.post("/catalogs/{rule_id}/publish")
def publish_catalog(rule_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    managed_rule(db, user, rule_id)

    def publish():
        draft = db.get(Rule, rule_id)
        demand(draft is not None, "清单草稿已删除，请刷新后重试", 409)
        codes = sorted(
            w.code for w in db.scalars(select(Warehouse)) if applies_to(draft.scope, draft.scope_code, w)
        )
        list(
            db.scalars(
                select(Warehouse).where(Warehouse.code.in_(codes)).order_by(Warehouse.code).with_for_update()
            )
        )
        draft = db.scalar(
            select(Rule).where(Rule.id == rule_id).with_for_update().execution_options(populate_existing=True)
        )
        link, base = draft_basis(db, draft, data.get("revision"), lock=True)
        package, preview = build_preview(db, draft, base, lock=True)
        demand(preview["preview_token"] == data.get("preview_token"), "预览已失效，请重新预览", 409)
        demand(preview["can_publish"], "请先备齐三张清单并保存修改")
        base.active = False
        db.flush()
        draft.package = package
        draft.active = True
        draft.state = "PUBLISHED"
        draft.published_at = now()
        draft.publisher = user.id
        db.delete(link)
        audit(
            db,
            user,
            "发布分类清单",
            rule_id=draft.id,
            source=base.id,
            sheets=preview["sheets"],
            sample_rows=preview["rows"],
            changed=preview["changed"],
            warehouses=preview["warehouses"],
        )
        db.flush()
        return rule_json(draft)

    return once(db, user, request, data, publish, replay_conflicts=True)
