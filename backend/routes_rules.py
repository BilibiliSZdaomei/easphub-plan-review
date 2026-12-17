"""Rule management, trial and publication endpoints."""

import csv
from copy import deepcopy
from io import StringIO

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select, tuple_

from . import snapshot_scope, v4, v4_sources
from .adapters import MAX_BYTES
from .api_common import context, once
from .auth import role, scope
from .catalog_store import clone_sheets
from .db import (
    CatalogDraft,
    Rule,
    Snapshot,
    Warehouse,
    audit,
    now,
    uid,
)
from .exceptions import demand
from .governance import MASTER_FIELDS, effective_input
from .markets import EUROPE, LEGACY_DEFAULT, applies_to, rule_scopes, superseded_codes
from .master_import import MASTER_ENGLISH, read_master
from .plans import calculation as plan_calculation
from .rule_policy import (
    DISABLE_REASONS,
    check_current_catalogs,
    check_master_scope,
    delete_rule_version,
    deletion_block,
    disable_block,
    editable_scope,
    ordinary_rule,
    rule_access,
    rule_json,
    rule_references,
)
from .rules import (
    DELAY_DEFAULTS,
    FLAG_LABELS,
    MODEL_V2,
    MODEL_V3,
    PARAM_LABELS,
    TURNOVER_DEFAULTS,
    V3_1130_REVISION,
    fingerprint,
    is_v3_1130,
    upgrade_to_v2,
    upgrade_to_v3,
    upgrade_to_v3_1130,
    upgrade_to_v4,
    validate_package,
)

router = APIRouter()


@router.get("/rules/master-template")
def master_template(ctx=Depends(context, scope="function"), lang: str = "zh"):
    _, user = ctx
    role(user, "REVIEWER")
    labels = (
        ["Material number", *(MASTER_ENGLISH[key] for key in MASTER_FIELDS)]
        if lang == "en"
        else ["物料号", *MASTER_FIELDS.values()]
    )
    buf = StringIO()
    csv.writer(buf).writerow(labels)
    content = "\ufeff" + buf.getvalue()
    return Response(
        content,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=material-master.csv"},
    )


@router.post("/rules/master-preview")
def master_preview(
    warehouse: str = Form(...), file: UploadFile = File(...), ctx=Depends(context, scope="function")
):
    _, user = ctx
    role(user, "REVIEWER")
    scope(user, warehouse)
    try:
        items = read_master(file.file.read(MAX_BYTES + 1), file.filename or "")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"warehouse": warehouse, "items": items}


@router.get("/rules")
def rules(ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")
    out = []
    warehouses = list(db.scalars(select(Warehouse)))
    catalog_sources = {link.draft_id: link.source_id for link in db.scalars(select(CatalogDraft))}
    references = rule_references(db)
    visible_snapshots = set(
        db.scalars(select(Snapshot.id).where(snapshot_scope.visible(Snapshot.warehouse, db, user)))
    )
    for r in db.scalars(select(Rule).order_by(Rule.created_at.desc())):
        try:
            rule_access(db, user, r.id)
            entry = rule_json(r, bool(r.proof and r.proof.get("snapshot_id") in visible_snapshots))
            affected = {w.code for w in warehouses if applies_to(r.scope, r.scope_code, w)}
            entry.update(
                catalog_draft=r.id in catalog_sources,
                catalog_source_id=catalog_sources.get(r.id),
                can_edit_scope=bool(affected and affected <= set(user.warehouses)),
            )
            blocked = deletion_block(r, entry["can_edit_scope"], entry["catalog_draft"], references)
            entry.update(can_delete=blocked is None, delete_blocked_reason=blocked)
            out.append(entry)
        except HTTPException:
            continue
    active = {(r["scope"], r["scope_code"]): r for r in out if r["active"] and r["state"] == "PUBLISHED"}
    active_scopes = set(active)
    for entry in out:
        affected = [w for w in warehouses if applies_to(entry["scope"], entry["scope_code"], w)]
        blocked = disable_block(
            entry["scope"],
            entry["scope_code"],
            entry["active"] and entry["state"] == "PUBLISHED",
            entry["can_edit_scope"],
            affected,
            active_scopes,
        )
        entry.update(can_disable=blocked is None, disable_blocked_reason=blocked)
    coverage = {}
    for w in db.scalars(select(Warehouse).where(Warehouse.code.in_(user.warehouses))):
        current = next((active[key] for key in rule_scopes(w) if key in active), None)
        coverage[w.code] = current["id"] if current else None
    return {
        "items": out,
        "labels": PARAM_LABELS,
        "flags": FLAG_LABELS,
        "coverage": coverage,
        "v2_defaults": DELAY_DEFAULTS,
        "v3_defaults": TURNOVER_DEFAULTS,
    }


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    return delete_rule_version(rule_id, data, request, ctx)


@router.post("/rules/{rule_id}/disable")
def disable_rule(rule_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")

    def disable():
        r = rule_access(db, user, rule_id)
        editable_scope(db, user, r.scope, r.scope_code)
        codes = [w.code for w in db.scalars(select(Warehouse)) if applies_to(r.scope, r.scope_code, w)]
        # Publications, catalog releases and deactivation serialize on the same warehouses.
        affected = list(
            db.scalars(
                select(Warehouse).where(Warehouse.code.in_(codes)).order_by(Warehouse.code).with_for_update()
            )
        )
        r = rule_access(db, user, rule_id, lock=True)
        demand(
            type(data.get("revision")) is int and data["revision"] == r.revision,
            "版本已更新，请刷新后重试",
            409,
        )
        scopes = {key for w in affected for key in rule_scopes(w)}
        active = set(
            db.execute(
                select(Rule.scope, Rule.scope_code)
                .where(
                    Rule.active.is_(True),
                    Rule.state == "PUBLISHED",
                    tuple_(Rule.scope, Rule.scope_code).in_(scopes),
                )
                .with_for_update(read=True)
            ).tuples()
        )
        blocked = disable_block(
            r.scope, r.scope_code, r.active and r.state == "PUBLISHED", True, affected, active
        )
        demand(not blocked, DISABLE_REASONS.get(blocked), 409)
        r.active = False
        r.state = "DISABLED"
        audit(db, user, "禁用审核标准", rule_id=r.id, name=r.name, scope=r.scope, scope_code=r.scope_code)
        db.flush()
        return {
            "id": r.id,
            "scope": r.scope,
            "scope_code": r.scope_code,
            "state": r.state,
            "active": r.active,
            "revision": r.revision,
        }

    result = once(db, user, request, data, disable, replay_conflicts=True)
    editable_scope(db, user, result["scope"], result["scope_code"])
    return result


@router.post("/rules")
def clone_rule(data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")

    def do():
        source_id = data.get("source_id")
        demand(isinstance(source_id, str) and source_id.strip(), "请选择基础标准")
        source = rule_access(db, user, source_id, lock=True)
        ordinary_rule(db, source)
        if "source_revision" in data:
            demand(
                type(data["source_revision"]) is int and source.revision == data["source_revision"],
                "基础标准已更新，请重新选择",
                409,
            )
        # Old clients can specify a warehouse by code alone. With neither field,
        # inherit the complete scope of the source.
        kind = data.get("scope", "WAREHOUSE" if "scope_code" in data else source.scope)
        code = data.get("scope_code", source.scope_code if kind == source.scope else None)
        demand(kind in ("WAREHOUSE", "MARKET", "DEFAULT"), "请选择规则适用范围")
        if kind != "DEFAULT":
            demand(isinstance(code, str) and code.strip(), "请选择具体的适用范围")
        if kind == "WAREHOUSE":
            scope(user, code)
        elif kind == "MARKET":
            demand(
                bool(
                    db.scalar(
                        select(Warehouse).where(Warehouse.code.in_(user.warehouses), Warehouse.market == code)
                    )
                ),
                "没有该市场权限",
                403,
            )
        else:
            demand(code in (None, "", EUROPE, LEGACY_DEFAULT), "请选择欧洲通用范围")
            allowed = db.scalars(select(Warehouse).where(Warehouse.code.in_(user.warehouses)))
            demand(any(applies_to("DEFAULT", EUROPE, w) for w in allowed), "没有欧洲市场的规则权限", 403)
            code = EUROPE
        editable_scope(db, user, kind, code)
        source_model = source.package.get("model", "0804")
        model = data.get("model", source_model)
        allowed = ("0804", MODEL_V2, MODEL_V3, v4.MODEL)
        demand(model in allowed[allowed.index(source_model) :], "请选择基础标准的模型或更新的版本")
        if "package" in data:
            package = data["package"]
            errors = validate_package(package)
            demand(not errors, {"message": "参数检查未通过", "issues": errors})
            demand(package.get("model", "0804") == model, "自定义参数与所选审核模型不一致")
        else:
            package = deepcopy(source.package)
            if model != source_model:
                package = (
                    upgrade_to_v4(package)
                    if model == v4.MODEL
                    else upgrade_to_v3(package)
                    if model == MODEL_V3
                    else upgrade_to_v2(package)
                )
            if package.get("master_data") and (
                kind != "WAREHOUSE" or code != package["master_data"]["warehouse"]
            ):
                package.pop("master_data")
        if model == MODEL_V3:
            package = (
                upgrade_to_v3_1130(package)
                if data.get("v3_revision") == V3_1130_REVISION or is_v3_1130(source.package)
                else upgrade_to_v3(package)
            )
        if model == v4.MODEL:
            package = upgrade_to_v4(package)
            demand(
                package.get("v4_source") == upgrade_to_v4(source.package)["v4_source"],
                "数据源与基础标准不一致",
            )
        if is_v3_1130(source.package):
            original = upgrade_to_v4(source.package) if model == v4.MODEL else source.package
            demand(package.get("keywords") == original["keywords"], "请在分类清单中维护分类")
        check_master_scope(package, kind, code)
        name = data.get("name", (source.name + " · 新版本")[:100])
        note = data.get("note", "")
        demand(isinstance(name, str) and 0 < len(name.strip()) <= 100, "标准名称需为 1 至 100 个字符")
        demand(isinstance(note, str) and len(note) <= 2000, "修改说明最长 2000 字")
        r = Rule(
            id=uid(),
            name=name.strip(),
            scope=kind,
            scope_code=code,
            package=package,
            creator=user.id,
            note=note.strip(),
        )
        db.add(r)
        audit(
            db,
            user,
            "创建规则草稿",
            rule_id=r.id,
            source=source.id,
            source_revision=source.revision,
            hash=fingerprint(package),
        )
        db.flush()
        clone_sheets(db, source.id, r.id)
        return rule_json(r)

    return once(db, user, request, data, do)


@router.patch("/rules/{rule_id}")
def update_rule(rule_id: str, data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")
    r = rule_access(db, user, rule_id)
    ordinary_rule(db, r)
    demand(r.state == "DRAFT", "已发布规则不可修改，请复制为新版本", 409)
    demand(r.revision == data.get("revision"), "规则已更新，请刷新", 409)
    editable_scope(db, user, r.scope, r.scope_code)
    package = data.get("package")
    demand(isinstance(package, dict), "规则参数格式有误")
    errors = validate_package(package)
    demand(not errors, {"message": "参数检查未通过", "issues": errors})
    if v4.is_v4(r.package):
        demand(
            v4.is_v4(package)
            and package["v4_revision"] == r.package["v4_revision"]
            and package.get("v4_source") == r.package["v4_source"],
            "请保留 V4 修订和数据源",
        )
    if is_v3_1130(r.package):
        demand(is_v3_1130(package), "1130 规则草稿不能降级")
        demand(package.get("keywords") == r.package["keywords"], "请在分类清单中维护分类")
    if package.get("model") == MODEL_V3:
        if not is_v3_1130(package):
            package = upgrade_to_v3(package)
    check_master_scope(package, r.scope, r.scope_code)
    r.package = deepcopy(package)
    r.note = str(data.get("note", ""))[:2000]
    r.proof = None
    audit(db, user, "修改规则草稿", rule_id=r.id, hash=fingerprint(package))
    db.flush()
    return rule_json(r)


def trial_baseline(db, rule, snapshot, *, lock=False):
    if snapshot.warehouse or rule.scope == "WAREHOUSE":
        return plan_calculation.active_rule(
            db, snapshot.warehouse or rule.scope_code, required=False, lock=lock
        )
    if rule.scope == "MARKET":
        lookup = select(Rule).where(
            Rule.state == "PUBLISHED",
            Rule.active.is_(True),
            Rule.scope == "MARKET",
            Rule.scope_code == rule.scope_code,
        )
        if lock:
            lookup = lookup.with_for_update(read=True).execution_options(populate_existing=True)
        local = db.scalar(lookup)
        if local:
            return local
    return snapshot_scope.regional_rule(db, lock=lock)


@router.post("/rules/{rule_id}/dry-run")
def dry_run(rule_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")
    r = rule_access(db, user, rule_id)
    ordinary_rule(db, r)

    def do():
        demand(r.state == "DRAFT", "请对草稿规则进行试算")
        demand(data.get("revision") == r.revision, "规则已更新，请刷新", 409)
        snap = db.get(Snapshot, data.get("snapshot_id"))
        demand(snap is not None, "请选择测试快照")
        snapshot_scope.authorize(db, user, snap.warehouse or EUROPE)
        warehouse = db.get(Warehouse, snap.warehouse) if snap.warehouse else None
        if r.scope == "DEFAULT" and r.scope_code == LEGACY_DEFAULT:
            r.scope_code = EUROPE
        editable_scope(db, user, r.scope, r.scope_code)
        if warehouse:
            demand(applies_to(r.scope, r.scope_code, warehouse), "试算快照不属于此规则的适用范围")
        else:
            affected = {w.code for w in db.scalars(select(Warehouse)) if applies_to(r.scope, r.scope_code, w)}
            demand(
                affected and affected <= snapshot_scope.european_codes(db), "全欧快照只适用于欧洲范围的标准"
            )
        errors = validate_package(r.package)
        demand(not errors, {"message": "参数检查未通过", "issues": errors})
        baseline = trial_baseline(db, r, snap)
        changes = []
        new_errors = []
        if baseline:
            current = db.scalar(
                select(Rule.id)
                .where(Rule.id == baseline.id, Rule.active.is_(True))
                .with_for_update(read=True)
            )
            demand(current is not None, "现行标准已更新，请重新试算", 409)
        check_current_catalogs(db, r, baseline)

        def outcome(result, inp):
            values = effective_input({"input": inp, "result": result})
            return {
                **{
                    key: values.get(key) for key in ("replacement_rate", "replacement_target", "sales_target")
                },
                "lower": result["lower"],
                "upper": result["upper"],
                "status": result["quantity_status"],
                "review_mode": result["review_mode"],
                "flags": result["manual_flags"],
                "data_status": result["data_status"],
                "future_qty": result["future_qty"],
                "turnover_warning": result.get("turnover_warning"),
                "delay": result.get("delay_replenishment") is True,
                **(
                    {
                        "large_value_flag": result.get("large_value_flag", ""),
                        "audit_abc": result.get("audit_abc"),
                        "sales_trend": result.get("sales_trend"),
                        "air_allowed": result.get("air_allowed"),
                    }
                    if result.get("v4_revision")
                    else {}
                ),
            }

        for candidate in (baseline, r):
            v4_sources.prepare_air(candidate, snap.items)
        for inp in snap.items:
            before = outcome(plan_calculation.plan_result(inp, baseline, snap.id), inp) if baseline else {}
            b = plan_calculation.plan_result(inp, r, snap.id)
            after = outcome(b, inp)
            new_error = b["data_status"] == "ERROR" and before.get("data_status") != "ERROR"
            if new_error:
                new_errors.append(inp["material_code"])
            if before != after:
                row = {
                    "material_code": inp["material_code"],
                    "material_name": inp.get("material_name"),
                    "before": before,
                    "after": after,
                }
                if new_error:
                    row["new_error_messages"] = [issue["message"] for issue in b["errors"]]
                changes.append(row)
        r.proof = {
            "package_hash": fingerprint(r.package),
            "snapshot_id": snap.id,
            "snapshot_name": snap.name,
            "baseline_rule_id": baseline.id if baseline else None,
            "baseline_name": baseline.name if baseline else "首次发布",
            "rows": len(snap.items),
            "changed": len(changes),
            "changes": changes,
            "new_errors": new_errors,
            "at": now(),
        }
        audit(
            db,
            user,
            "规则试算",
            snap.warehouse,
            rule_id=r.id,
            changed=len(changes),
            new_errors=len(new_errors),
        )
        db.flush()
        return rule_json(r)

    return once(db, user, request, data, do)


@router.get("/rules/{rule_id}/coverage")
def rule_coverage(rule_id: str, at: str, ctx=Depends(context, scope="function")):
    from .rule_coverage import coverage

    db, user = ctx
    role(user, "REVIEWER")
    rule = rule_access(db, user, rule_id)
    demand(rule.proof and rule.proof.get("at") == at, "试算记录已更新，请刷新", 409)
    return coverage(db, user, rule)


@router.get("/rules/{rule_id}/trial-impacts")
def trial_impacts(
    rule_id: str,
    q: str = "",
    page: int = Query(1, ge=1),
    at: str = "",
    errors_only: bool = False,
    ctx=Depends(context, scope="function"),
):
    db, user = ctx
    role(user, "REVIEWER")
    rule = rule_access(db, user, rule_id)
    proof = rule.proof
    demand(proof, "尚无试算记录", 404)
    snap = db.get(Snapshot, proof["snapshot_id"])
    demand(snap is not None, "找不到试算快照", 404)
    snapshot_scope.authorize(db, user, snap.warehouse or EUROPE)
    demand(not at or proof["at"] == at, "试算记录已更新，请刷新", 409)
    recorded = proof.get("changes", [])
    rows = recorded
    if errors_only:
        by_code = {row["material_code"]: row for row in recorded}
        rows = [
            by_code.get(code, {"material_code": code, "before": {}, "after": {}})
            for code in proof["new_errors"]
        ]
    query = q.strip().casefold()
    matches = (
        [
            row
            for row in rows
            if query in (row["material_code"] + " " + (row.get("material_name") or "")).casefold()
        ]
        if query
        else rows
    )
    size = 20
    return {
        "items": matches[(page - 1) * size : page * size],
        "total": len(matches),
        "recorded": len(recorded),
        "changed": proof["changed"],
        "page_size": size,
    }


@router.post("/rules/{rule_id}/publish")
def publish_rule(rule_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")
    r = rule_access(db, user, rule_id)
    ordinary_rule(db, r)

    def do():
        demand(r.state == "DRAFT", "此规则已发布", 409)
        demand(r.revision == data.get("revision"), "规则内容已变更，请刷新", 409)
        demand(
            not v4.is_v4(r.package) or r.package["v4_revision"] == v4.REVISION,
            "请按现行 V4 口径复制草稿并重新试算",
            409,
        )
        demand(
            r.proof and r.proof["package_hash"] == fingerprint(r.package) and not r.proof["new_errors"],
            "请先完成试算并解决新增数据或区间错误",
        )
        demand(str(data.get("reason") or "").strip(), "请填写发布说明")
        affected = db.scalars(select(Warehouse)).all()
        demand(r.scope != "DEFAULT" or r.scope_code == EUROPE, "请按欧洲适用范围重新试算", 409)
        codes = {w.code for w in affected if applies_to(r.scope, r.scope_code, w)}
        demand(codes <= set(user.warehouses), "没有全部受影响仓库的规则发布权限", 403)
        # Serialize overlapping publications on the warehouse rows, including first publication.
        list(
            db.scalars(
                select(Warehouse).where(Warehouse.code.in_(codes)).order_by(Warehouse.code).with_for_update()
            )
        )
        trial_snapshot = db.get(Snapshot, r.proof["snapshot_id"])
        baseline = trial_baseline(db, r, trial_snapshot, lock=True)
        check_current_catalogs(db, r, baseline)
        demand(
            r.proof.get("baseline_rule_id") == (baseline.id if baseline else None),
            "试算后现行规则已更新，请重新试算",
            409,
        )
        for old in db.scalars(
            select(Rule)
            .where(
                Rule.scope == r.scope,
                Rule.scope_code.in_(superseded_codes(r.scope, r.scope_code, affected)),
                Rule.active.is_(True),
            )
            .with_for_update()
        ):
            old.active = False
        db.flush()
        r.state = "PUBLISHED"
        r.active = True
        r.published_at = now()
        r.publisher = user.id
        r.note = data["reason"]
        audit(db, user, "发布规则", rule_id=r.id, scope=r.scope, scope_code=r.scope_code, reason=r.note)
        db.flush()
        return rule_json(r)

    return once(db, user, request, data, do)
