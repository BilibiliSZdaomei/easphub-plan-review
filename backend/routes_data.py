"""Warehouse data, import previews and commit endpoints."""

import hashlib
import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import defer
from sqlalchemy.exc import IntegrityError

from . import plan_undo, snapshot_scope
from .adapters import FIELDS, MAX_BYTES, PLAN_QUANTITIES, normalize
from .api_common import context, file_request_slot, once
from .auth import role, scope
from .db import (
    Job,
    Idempotency,
    Mapping,
    Rule,
    Snapshot,
    audit,
    now,
    uid,
)
from .exceptions import demand
from .job_access import checked_import_result, import_role, job_access
from .jobs import FILES
from .markets import EUROPE
from .periods import period_info
from .plans import access as plan_access
from .plans import calculation as plan_calculation
from .plans.imports import prepare_plan_import
from .roles import has_role
from .rules import fingerprint, number
from .v4 import OPEN_SCHEMAS

router = APIRouter()


@router.get("/fields")
def fields(ctx=Depends(context, scope="function")):
    return FIELDS


@router.get("/snapshot-scopes")
def snapshot_scopes(ctx=Depends(context, scope="function")):
    db, user = ctx
    can_read, can_write = snapshot_scope.shared_access(db, user)
    return {"europe": can_read, "can_publish_europe": can_write and has_role(user, "REVIEWER")}


@router.get("/snapshots")
def snapshots(warehouse: str = "", ctx=Depends(context, scope="function")):
    db, user = ctx
    length = func.json_length if db.get_bind().dialect.name == "mysql" else func.json_array_length
    query = (
        select(Snapshot, length(Snapshot.items))
        .where(snapshot_scope.visible(Snapshot.warehouse, db, user))
        .options(defer(Snapshot.items))
    )
    if warehouse:
        snapshot_scope.authorize(db, user, warehouse)
        allowed = Snapshot.warehouse == snapshot_scope.stored(warehouse)
        if warehouse in snapshot_scope.european_codes(db):
            allowed = or_(allowed, Snapshot.warehouse.is_(None))
        query = query.where(allowed)
    query = query.order_by(
        Snapshot.warehouse.is_(None), Snapshot.as_of.desc(), Snapshot.created_at.desc(), Snapshot.id.desc()
    )
    return [
        {
            "id": s.id,
            "name": s.name,
            "warehouse": s.warehouse or EUROPE,
            "as_of": s.as_of,
            "rows": count,
            "net_mode": s.net_mode,
            "basis": s.basis,
            "created_at": s.created_at,
            "source_id": s.source_id,
        }
        for s, count in db.execute(query)
    ]


@router.get("/snapshots/{snapshot_id}/materials")
def materials(snapshot_id: str, q: str = "", ctx=Depends(context, scope="function")):
    db, user = ctx
    s = db.get(Snapshot, snapshot_id)
    demand(s is not None, "快照不存在", 404)
    snapshot_scope.authorize(db, user, s.warehouse or EUROPE)
    return [
        {
            "material_code": i["material_code"],
            "material_name": i.get("material_name", ""),
            "net_supply_before_plan": i.get("net_supply_before_plan"),
            "open_order_net_qty": i.get("open_order_net_qty"),
            "current_sales": i.get("current_sales"),
            "shortage_qty": i.get("shortage_qty"),
        }
        for i in s.items
        if q.casefold() in (i["material_code"] + " " + (i.get("material_name") or "")).casefold()
    ][:100]


@router.get("/mappings")
def mappings(ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")
    return [
        {"id": m.id, "name": m.name, "warehouse": m.warehouse or EUROPE, "config": m.config}
        for m in db.scalars(select(Mapping).where(snapshot_scope.visible(Mapping.warehouse, db, user)))
    ]


@router.post("/mappings")
def create_mapping(data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "REVIEWER")
    snapshot_scope.authorize(db, user, data.get("warehouse"), write=True)

    def do():
        demand(data.get("name"), "请填写映射名称")
        config = data.get("config", {})
        demand(set(config) <= set(FIELDS), "映射包含未知字段")
        m = Mapping(
            id=uid(),
            name=data["name"],
            warehouse=snapshot_scope.stored(data["warehouse"]),
            config=config,
            creator=user.id,
        )
        db.add(m)
        audit(db, user, "保存字段映射", m.warehouse, mapping_id=m.id, name=m.name)
        return {"id": m.id}

    return once(db, user, request, data, do)


@router.post("/imports", dependencies=[Depends(file_request_slot, scope="function")])
# Keep the entire sequence on a worker thread. Waiting for an idempotency
# write lock on the event loop could stall the in-flight request that owns it.
def upload(
    request: Request,
    file: UploadFile = File(...),
    warehouse: str = Form(...),
    kind: str = Form("standard"),
    net_mode: str = Form("NET_PROVIDED"),
    mapping: str = Form("{}"),
    sheet_name: str = Form(""),
    version_id: str = Form(""),
    ctx=Depends(context, scope="function"),
):
    db, user = ctx
    if kind == "plan":
        scope(user, warehouse)
    else:
        snapshot_scope.authorize(db, user, warehouse, write=True)
    role(user, import_role(kind))
    demand(
        kind in ("v3", "v2", "legacy", "standard", "plan", "inventory", "transit", "onorder", "targets"),
        "不支持的数据类型",
    )
    try:
        map_values = json.loads(mapping)
    except ValueError:
        raise HTTPException(422, "字段映射格式有误")
    demand(isinstance(map_values, dict) and set(map_values) <= set(FIELDS), "字段映射包含未知字段")
    limit = (
        32 * 1024 * 1024
        if kind in ("plan", "standard", "v3") and (file.filename or "").lower().endswith(".xlsx")
        else MAX_BYTES
    )
    blob = file.file.read(limit + 1)
    demand(len(blob) <= limit, f"文件超过{limit // 1024 // 1024}MiB", 413)
    if kind == "plan" and version_id:
        batch, ver = plan_access.version_access(db, user, version_id, lock=False)
        plan_access.editable(user, batch, ver, ver.revision)
        demand(warehouse == batch.warehouse, "导入仓库与计划仓库不一致")
        validation_rule = db.get(Rule, ver.rule_id)
    else:
        validation_rule = (
            plan_calculation.active_rule(db, warehouse, required=False)
            if kind in ("v3", "v2", "legacy", "standard", "plan")
            else None
        )
    from .import_transfer import MEDIA, REUSE_MEDIA, needs_reference, restore_upload
    original_hash = None
    if file.content_type in (MEDIA, REUSE_MEDIA):
        demand(kind == "plan" and version_id and (file.filename or "").lower().endswith(".xlsx"),
               "压缩上传仅适用于计划工作簿", 415)
        reuse = file.content_type == REUSE_MEDIA
        demand(blob[:4] == (b"PRU2" if reuse else b"PRU1"), "请使用普通方式重新上传", 415)
        from .catalog_transfer import for_upload
        archive = for_upload(db, validation_rule) if reuse and needs_reference(blob) else None
        try:
            blob, original_hash = restore_upload(blob, archive)
        except ValueError as exc:
            raise HTTPException(415, "请使用普通方式重新上传") from exc
    if validation_rule:
        # A queued import needs this exact version after the upload transaction commits.
        available = db.scalar(select(Rule.id).where(Rule.id == validation_rule.id).with_for_update(read=True))
        demand(available is not None, "校验标准已更新，请重新导入", 409)
    job_id = uid()
    from . import capacity, file_store
    capacity.require_space()
    file_id = job_id + Path(file.filename or "").suffix.lower()
    demand(file_store.FILE.fullmatch(file_id), "文件扩展名无效")
    token = request.headers.get("Idempotency-Key", "")
    if token:
        demand(len(token) <= 100, "操作标识过长")
        key = hashlib.sha256((user.id + request.url.path + token).encode()).hexdigest()
        digest = fingerprint([warehouse, kind, version_id, file.filename, map_values, net_mode,
                              sheet_name, original_hash or hashlib.sha256(blob).hexdigest()])
        saved = db.get(Idempotency, key)
        if saved is None:
            db.add(Idempotency(key=key,digest=digest,response={"id":job_id,"state":"QUEUED"}))
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                saved = db.get(Idempotency,key)
                if saved is None:
                    raise
        if saved:
            demand(saved.digest == digest, "同一操作对应不同的上传内容", 409)
            prior = job_access(db, user, saved.response["id"])
            return {"id": prior.id, "state": prior.state}
    file_store.save(FILES / file_id, blob)
    job = Job(
        id=job_id,
        kind="import",
        user_id=user.id,
        warehouse=warehouse,
        payload={
            "file_id": file_id,
            "filename": Path(file.filename or "data.xlsx").name,
            "kind": kind,
            "net_mode": net_mode,
            "mapping": map_values,
            "sheet_name": sheet_name or None,
            "validation_rule_id": validation_rule.id if validation_rule else None,
            "version_id": version_id or None,
            **({"client_file_sha256": original_hash} if original_hash else {}),
        },
    )
    db.add(job)
    audit(db, user, "上传数据", warehouse, job_id=job_id, filename=job.payload["filename"])
    return {"id": job_id, "state": "QUEUED"}


@router.post("/imports/{job_id}/impact")
def import_impact(job_id: str, data: dict, ctx=Depends(context, scope="function")):
    from .governance import effective_input
    from .periods import previous_sales_months
    from .quantity_review import decision_facts, quantity_change

    db, user = ctx
    j = job_access(db, user, job_id)
    demand(
        j.kind == "import" and j.payload.get("kind") == "plan" and j.state == "DONE" and not j.committed_id,
        "请重新检查文件",
        409,
    )
    result = checked_import_result(db, j)
    demand(not result["issues"], "请先解决导入错误")
    batch, ver = plan_access.version_access(db, user, data.get("version_id"), lock=False)
    plan_access.editable(user, batch, ver, data.get("revision"))
    demand(j.payload.get("version_id") == ver.id and j.warehouse == batch.warehouse, "文件与计划不匹配")
    rows, full, mode, skipped, choices, adopted = prepare_plan_import(db, batch, ver, j, result, data)
    before = {r["input"]["material_code"]: effective_input(r) for r in ver.items}
    after = {r["input"]["material_code"]: effective_input(r) for r in rows}
    by_code = {code.casefold(): code for code in after}
    file_codes = {by_code.get(item["material_code"].casefold()) for item in result["items"]}
    touched = before.keys() & after.keys() & file_codes
    removed = sorted(before.keys() - after.keys())
    added = sorted(after.keys() - before.keys())
    carried = sorted(before.keys() - file_codes) if mode == "update_quantities" else []
    positions = result.get("field_positions", {})
    adjusted = {"sea_plan_qty": "trial_sea_qty", "air_plan_qty": "trial_air_qty"}
    absent = [key for key in PLAN_QUANTITIES if key not in positions and
              (ver.seq == 1 or adjusted[key] not in positions)] if "field_positions" in result else []
    blank = Counter()
    zeros = Counter()
    effective_preview = []
    for plan in result["items"]:
        code = by_code.get(plan["material_code"].casefold())
        if code is None:
            continue
        if len(effective_preview) < 8:
            effective_preview.append({"code": code, "sea": after[code].get("sea_plan_qty"),
                                      "air": after[code].get("air_plan_qty")})
        for key in PLAN_QUANTITIES:
            if key in absent:
                continue
            value = plan["source_values"].get(key)
            if ver.seq > 1 and adjusted[key] in positions:
                value = plan["source_values"].get(adjusted[key])
            if value in (None, ""):
                blank[key] += 1
            elif str(value).strip() == "0":
                zeros[key] += 1
    expected = (
        list(previous_sales_months(batch.period)) if period_info(batch.period, strict=False)["start"] else []
    )
    labels = next((item["month_labels"] for item in result["items"] if item.get("month_labels")), [])
    from .rules import corrected_v3, sales_input_errors

    package = db.get(Rule, ver.rule_id).package
    from .plans.quantities import declaration_errors

    required = []
    for row in rows:
        source = row["input"]
        errors = sales_input_errors(source) if corrected_v3(package) else []
        errors.extend(plan_calculation.stock_basis_errors(source, package))
        errors.extend(declaration_errors(source))
        if errors:
            required.append({"code": source["material_code"], "messages": [x["message"] for x in errors]})
    return {
        **quantity_change(before.values(), after.values()),
        "mode": mode,
        "revision": ver.revision,
        "required_count": len(required),
        "required": required[:40],
        "added": added,
        "updated": len(touched),
        "removed": removed,
        "carried": len(carried),
        "adopted": len(adopted),
        "effective_preview": effective_preview,
        "skipped": skipped,
        "blank": blank,
        "zeros": zeros,
        "absent": absent,
        "months": labels,
        "expected_months": expected,
        "checks": decision_facts(rows),
    }


@router.post("/imports/{job_id}/commit")
def commit_import(job_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    j = job_access(db, user, job_id, lock=True)

    def do():
        demand(j.state == "DONE", "文件检查尚未完成")
        demand(not j.committed_id, "该文件任务已经确认，请查看已有结果", 409)
        result = checked_import_result(db, j)
        if result["issues"]:
            issue = result["issues"][0]
            raise HTTPException(422, f"第 {issue['row']} 行 {issue['material_code']} · {issue['message']}")
        kind = j.payload["kind"]
        if kind == "plan":
            role(user, "PLANNER")
            batch, ver = plan_access.version_access(db, user, data.get("version_id"))
            plan_access.editable(user, batch, ver, data.get("revision"))
            demand(batch.warehouse == j.warehouse, "导入仓库与计划仓库不一致")
            demand(
                not j.payload.get("version_id") or j.payload["version_id"] == ver.id, "该文件属于其他计划版本"
            )
            undo_before = plan_undo.capture(ver)
            rows, full, mode, skipped, choices, adopted = prepare_plan_import(db, batch, ver, j, result, data)
            if full:
                ver.snapshot_id = None
            ver.items = rows
            batch.updated_at = now()
            j.committed_id = ver.id
            db.flush()
            plan_undo.record(db, user, ver, undo_before, "导入计划")
            audit(
                db,
                user,
                "确认计划导入",
                j.warehouse,
                batch.id,
                ver.id,
                job_id=j.id,
                rows=len(rows),
                mode=mode,
                adjusted_rows=len(choices),
                adopted_adjustments=len(adopted),
                material_before=undo_before.rows,
                material_after=rows,
            )
            return {
                "version_id": ver.id,
                "revision": ver.revision,
                "skipped_released": skipped,
                "adopted_adjustments": len(adopted),
            }
        role(user, import_role(kind))
        snapshot_scope.authorize(db, user, j.warehouse, write=True)
        demand(
            data.get("name") and data.get("as_of") and data.get("basis"),
            "请填写快照名称、数据日期和净额口径说明",
        )
        from datetime import date

        try:
            date.fromisoformat(data["as_of"])
        except (ValueError, TypeError):
            raise HTTPException(422, "数据日期必须是有效的年月日")
        items = deepcopy(result["items"])
        mode = (
            "OPEN_PROVIDED"
            if items and items[0].get("source_schema") in OPEN_SCHEMAS
            else result["net_mode"]
        )
        demand(
            not (mode == "COMPONENTS" and data.get("demand_already_deducted")),
            "分项模式不能再次抵扣已扣过的需求",
        )
        if kind in ("inventory", "transit", "onorder", "targets"):
            base = db.get(Snapshot, data.get("base_snapshot_id"))
            demand(
                base is not None and base.warehouse == snapshot_scope.stored(j.warehouse),
                "请选择同仓基础快照",
            )
            updates = plan_calculation.material_index(items)
            items = deepcopy(base.items)
            known = plan_calculation.material_index(items)
            missing = {updates[key]["material_code"] for key in updates.keys() - known.keys()}
            demand(not missing, "基础快照未包含物料：" + "、".join(sorted(missing)[:8]))
            keys = {
                "inventory": ["on_hand_qty"],
                "transit": ["in_transit_qty"],
                "onorder": ["on_order_qty"],
                "targets": [
                    "replacement_target",
                    "sales_target",
                    "replacement_rate",
                    "fleet_qty",
                    "future_fleet_qty",
                    "vehicle_model",
                    "vehicle_parc",
                    "avg_sales_3m",
                    "avg_sales_6m",
                    "is_key_model",
                    "material_abc",
                ],
            }[kind]
            if base.net_mode == "OPEN_PROVIDED":
                demand(
                    kind in ("inventory", "targets"),
                    "1130 未清由计划员维护。请导入包含最新未清数量的完整数据。",
                )
            mode = base.net_mode if kind == "targets" or base.net_mode == "OPEN_PROVIDED" else "COMPONENTS"
            for idx, inp in enumerate(items):
                change = updates.get(inp["material_code"].strip().casefold())
                if change:
                    demand(
                        change["uom"] == inp.get("uom", "PCS"),
                        "计量单位不同，请先按标准单位转换：" + inp["material_code"],
                    )
                    for k in keys:
                        if change.get(k) is not None:
                            inp[k] = change[k]
                    inp["source_update"] = change["source"]
                if mode == "COMPONENTS" and kind != "targets":
                    mode = "COMPONENTS"
                    inp = normalize(
                        inp, inp["source"]["row"], inp["source"]["sheet"], inp["source"]["file"], mode
                    )
                # Assign back after normalization so net supply uses the new component.
                items[idx] = inp
        demand(
            not (mode == "COMPONENTS" and data.get("demand_already_deducted")),
            "分项模式不能再次抵扣已扣过的需求",
        )
        if data.get("mapping_id"):
            mapping_record = db.get(Mapping, data["mapping_id"])
            demand(
                mapping_record is not None and mapping_record.warehouse == snapshot_scope.stored(j.warehouse),
                "映射不属于该仓库",
            )
            demand(mapping_record.config == j.payload.get("mapping"), "已保存映射与本次实际使用的映射不一致")
        if kind in ("standard", "v3", "v2", "legacy"):
            active = plan_calculation.active_rule(db, j.warehouse, required=False)
            if active:
                for inp in items:
                    plan_calculation.require_current_sales(inp, active.package, inp["source"]["row"])
        if mode == "COMPONENTS":
            for inp in items:
                for key in ("on_hand_qty", "in_transit_qty", "on_order_qty", "demand_deduction_qty"):
                    try:
                        n = number(inp.get(key))
                    except ValueError:
                        n = None
                    demand(n is not None, "分项模式缺少有效的" + FIELDS[key] + "：" + inp["material_code"])
                vals = [
                    number(inp[k])
                    for k in ("on_hand_qty", "in_transit_qty", "on_order_qty", "demand_deduction_qty")
                ]
                inp["net_supply_before_plan"] = str(vals[0] + vals[1] + vals[2] - vals[3])
        elif mode == "OPEN_PROVIDED":
            for inp in items:
                try:
                    number(inp.get("open_order_net_qty"))
                except ValueError as exc:
                    raise HTTPException(422, "未清数量无效：" + inp["material_code"]) from exc
        else:
            for inp in items:
                if result["kind"] == "v3" and inp.get("net_supply_before_plan") in (None, ""):
                    continue  # Keep unavailable stock distinct from zero for review.
                try:
                    n = number(inp.get("net_supply_before_plan"))
                except ValueError:
                    n = None
                demand(n is not None, "审核前净额无效：" + inp["material_code"])
        snap = Snapshot(
            id=uid(),
            warehouse=snapshot_scope.stored(j.warehouse),
            name=data["name"],
            as_of=data["as_of"],
            net_mode=mode,
            basis=data["basis"],
            items=items,
            source_id=j.id,
            mapping_id=data.get("mapping_id"),
            creator=user.id,
            digest=fingerprint(items),
        )
        db.add(snap)
        j.committed_id = snap.id
        audit(
            db,
            user,
            "发布数据快照",
            j.warehouse,
            snapshot_id=snap.id,
            rows=len(items),
            net_mode=mode,
            basis=data["basis"],
        )
        db.flush()
        return {"snapshot_id": snap.id, "rows": len(items)}

    return once(db, user, request, data, do)
