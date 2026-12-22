"""Resolve the effective standard, normalize plan inputs and compute results."""

from copy import deepcopy

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import defer, load_only

from .. import releases, snapshot_scope, v4, v4_sources
from ..adapters import boolean, canonical, v2_sales
from ..db import Rule, Snapshot, Warehouse
from ..exceptions import demand
from ..governance import apply_governance
from ..markets import rule_scopes
from ..rules import (
    MODEL_V3,
    calculate,
    canonical_reason,
    corrected_v3,
    is_v3_1130,
    number,
    pending_plan_result,
    sales_input_errors,
    serial,
    v4_fields,
)


def require_current_sales(item, package, line=None):
    if corrected_v3(package):
        errors = sales_input_errors(item)
        if errors:
            prefix = f"第 {line} 行 " if line is not None else ""
            raise HTTPException(
                422,
                prefix
                + str(item.get("material_code") or "")
                + " · "
                + "；".join(error["message"] for error in errors),
            )


def stock_basis_errors(item, package):
    if (
        is_v3_1130(package)
        and item.get("source_schema") not in v4.OPEN_SCHEMAS
        and item.get("open_order_net_qty") in (None, "")
    ):
        return [
            {
                "field": "open_order_net_qty",
                "message": "请核对并填写 1130 未清数量（在途＋在订－缺货），无则填 0",
            }
        ]
    return []


def check_submission_inputs(rows, package):
    from .quantities import check_declaration

    for row in rows:
        check_declaration(row["input"])
    if package.get("model") not in (MODEL_V3, v4.MODEL):
        return
    demand(
        corrected_v3(package), "本草稿仍按旧版 V3 计算，请更换计算依据，选用现行标准并确认差异后再提交", 409
    )
    for line, row in enumerate(rows, 1):
        require_current_sales(row["input"], package, line)
        errors = stock_basis_errors(row["input"], package)
        if errors:
            raise HTTPException(422, f"第 {line} 行 {row['input']['material_code']} · {errors[0]['message']}")


def plan_rule(db, rule_id):
    # Rule trials can record thousands of changes. Plan reads use the published package only.
    return db.get(Rule, rule_id, options=[defer(Rule.proof)])


def active_rule(db, warehouse, required=True, *, lock=False, header_only=False):
    if warehouse == snapshot_scope.EUROPE:
        rule = snapshot_scope.regional_rule(db, lock=lock, header_only=header_only)
        if required and not rule:
            raise HTTPException(422, "尚未配置全欧通用标准")
        return rule
    w = db.get(Warehouse, warehouse, with_for_update={"read": True} if lock else None)
    demand(w is not None, "仓库不存在", 404)
    for kind, code in rule_scopes(w):
        lookup = select(Rule).where(
            Rule.active.is_(True), Rule.state == "PUBLISHED", Rule.scope == kind, Rule.scope_code == code
        )
        if header_only:
            lookup = lookup.options(load_only(Rule.id, Rule.name))
        if lock:
            lookup = lookup.with_for_update(read=True).execution_options(populate_existing=True)
        rule = db.scalar(lookup)
        if rule:
            return rule
    if required:
        raise HTTPException(422, "该仓库尚未配置已发布审核标准")
    return None


PLAN_FIELDS = ("sea_plan_qty", "air_plan_qty", "reason", "reason_code", "air_reason")
REFERENCE_FIELDS = {
    "material_name",
    "material_type",
    "vehicle_model",
    "local_abc",
    "material_abc",
    "is_key_model",
    "fleet_qty",
    "vehicle_parc",
    "future_fleet_qty",
    "large_value_flag",
    "monthly_sales",
    "current_sales",
    "shortage_qty",
    "on_hand_qty",
    "net_supply_before_plan",
    "replacement_rate",
    "replacement_target",
    "sales_target",
}
SUPPLY_COMPONENTS = ("on_hand_qty", "in_transit_qty", "on_order_qty", "demand_deduction_qty")


def reference_changes(item, edits, components=False, package=None):
    """Return only planner-owned inputs and any values derived from their edits."""
    allowed = REFERENCE_FIELDS | (set(SUPPLY_COMPONENTS) if components else set())
    if package and is_v3_1130(package):
        allowed = (allowed - {"net_supply_before_plan"}) | {"open_order_net_qty"}
    if package and v4.is_v4(package):
        allowed = allowed - {"large_value_flag"}
    demand(isinstance(edits, dict) and set(edits) <= allowed, "包含不可编辑的基础数据字段")
    changes = {}
    for key, raw in edits.items():
        if key == "monthly_sales":
            demand(isinstance(raw, list) and len(raw) == 6, "请按从早到晚提供六个月的销量")
            demand(
                all(v is None or isinstance(v, (int, float, str)) and len(str(v)) <= 80 for v in raw),
                "月销量格式无效",
            )
            months = list(item.get("month_labels") or item.get("monthly_sales") or {})
            if len(months) != 6:
                months = [f"第{i}月销量" for i in range(1, 7)]
            changes[key] = dict(zip(months, map(canonical, raw)))
            changes["month_labels"] = months
            changes["avg_sales_3m"], changes["avg_sales_6m"] = v2_sales(raw[-3:]), v2_sales(raw)
            if item.get("v4_supplied_averages"):
                changes["v4_supplied_averages"] = []
        else:
            demand(
                raw is None or isinstance(raw, (str, float, int)) and len(str(raw)) <= 300, "基础字段格式无效"
            )
            if key == "is_key_model":
                demand(raw in (None, "") or boolean(raw) is not None, "请选择是否为重点车型")
                changes[key] = boolean(raw)
            elif key == "replacement_rate" and raw not in (None, ""):
                try:
                    changes[key] = serial(number(raw))
                except ValueError as error:
                    raise HTTPException(422, "更换率：" + str(error)) from error
            else:
                changes[key] = canonical(raw) or None
    if "open_order_net_qty" in changes and changes["open_order_net_qty"] is not None:
        try:
            number(changes["open_order_net_qty"])
            demand("%" not in str(changes["open_order_net_qty"]), "未清数量请输入件数")
        except ValueError as exc:
            raise HTTPException(422, "未清数量请输入有效数字") from exc
    if components and not (package and is_v3_1130(package)):
        demand("net_supply_before_plan" not in edits, "分项库存的净额由系统计算")
        if set(edits).intersection(SUPPLY_COMPONENTS):
            combined = {**item, **changes}
            try:
                parts = [number(combined.get(k)) for k in SUPPLY_COMPONENTS]
                changes["net_supply_before_plan"] = (
                    serial(parts[0] + parts[1] + parts[2] - parts[3]) if None not in parts else None
                )
            except ValueError:
                changes["net_supply_before_plan"] = "分项数量无效"
    return changes


def material_index(items):
    # Old snapshots can predate case-insensitive duplicate checks. Never pick an arbitrary match.
    releases.unique_materials(item["material_code"] for item in items)
    return {v4_sources.sku(item["material_code"]): item for item in items}


def plan_sources(db, version):
    if version.snapshot_id is None:
        return None
    return material_index(db.get(Snapshot, version.snapshot_id).items)


def plan_input(plan, sources, *, replace_plan=False, previous=None):
    code = plan.get("material_code")
    demand(isinstance(code, str) and bool(code.strip()), "请输入物料号")
    code = code.strip()
    if previous and (sources is None or previous.get("reference_origin")):
        inp = deepcopy(previous)
        if not previous.get("reference_origin") and plan.get("material_name"):
            inp["material_name"] = str(plan["material_name"]).strip()
    elif sources is None:
        inp = {
            "material_code": code,
            "material_name": str(plan.get("material_name") or "").strip(),
            "sea_plan_qty": "0",
            "air_plan_qty": "0",
        }
    else:
        key = v4_sources.sku(code)
        demand(key in sources, "未在选定快照找到物料：" + code)
        inp = deepcopy(sources[key])
    inp.update({key: plan.get(key) for key in PLAN_FIELDS if replace_plan or key in plan})
    if "reason_code" in inp:
        inp["reason_code"] = canonical_reason(inp["reason_code"])
    return inp


def plan_result(item, rule, snapshot_id):
    lookup = v4_sources.basis(item, rule) if v4.is_v4(rule.package) else None
    if snapshot_id is not None or item.get("reference_origin"):
        result = calculate(item, rule.package, lookup=lookup)
        if v4.is_v4(rule.package) and any(item.get(k) not in (None, "") for k in ("trial_sea_qty", "trial_air_qty")):
            result["imported_trial_advice"] = v4.adjusted_advice(
                item, result, item.get("trial_sea_qty"), rule.package["params"], item.get("trial_air_qty")
            )
        return result
    result = pending_plan_result(item)
    if lookup is not None:
        result.update(v4_fields(item, rule.package, lookup))
    _, basis = apply_governance(item, rule.package)
    if basis:
        result["master_basis"] = basis
    return result
