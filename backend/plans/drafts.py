"""Create a plan and edit draft rows. No submission or review state changes."""

from copy import deepcopy
from datetime import datetime

from sqlalchemy.orm import defer

from .. import plan_undo, releases, snapshot_scope, v4_sources
from ..auth import role, scope
from ..db import (
    Batch,
    Warehouse,
    Rule,
    Snapshot,
    Version,
    audit,
    now,
    uid,
)
from ..exceptions import demand
from ..plan_reference_excel import attach_catalog
from ..governance import MASTER_FIELDS
from ..markets import MARKET_NAMES, market_key
from ..periods import period_info
from ..rules import (
    canonical_reason,
    number,
)
from ..version_rows import stage_review_rows
from .access import editable, version_access
from .calculation import (
    PLAN_FIELDS,
    active_rule,
    plan_input,
    plan_result,
    plan_sources,
    reference_changes,
    require_current_sales,
)
from .counts import summary, version_counts
from .notifications import notify
from .row_store import _store_row_updates


def plan_title(db, user, warehouse, data):
    # Existing clients and historical imports supply only a free-text title.
    if "replenishment_type" not in data:
        return str(data.get("title") or "").strip()
    value = data["replenishment_type"]
    demand(isinstance(value, str) and value.strip() and not any(ord(c) < 32 for c in value),
           "请填写补货类型")
    day = data.get("plan_date")
    try:
        date = datetime.strptime(day, "%Y-%m-%d")
    except (TypeError, ValueError):
        demand(False, "计划日期无效，请重新打开新建计划")
    market = db.get(Warehouse, warehouse).market
    label = MARKET_NAMES.get(market_key(market), market)
    title = f"{value.strip()}-{date:%Y%m%d}-{label}-{user.name.strip()}"
    demand(len(title) <= 120, "计划名称过长，请缩短补货类型")
    return title


def new_batch(db, user, data, *, copied_from=None, source_rows=None):
    role(user, "PLANNER")
    warehouse = data.get("warehouse")
    scope(user, warehouse)
    snapshot_id = data.get("snapshot_id")
    snapshot = None
    if snapshot_id is not None:
        snapshot = db.get(Snapshot, snapshot_id)
        demand(snapshot_scope.applicable(db, snapshot, warehouse), "请选择本仓有效数据快照")
    title = plan_title(db, user, warehouse, data)
    period = str(data.get("period") or "").strip()
    demand(bool(title) and len(title) <= 120 and bool(period) and len(period) <= 30, "请填写计划名称和周期")
    period_info(period)
    rule = active_rule(db, warehouse, lock=True)
    demand(
        not data.get("expected_rule_id") or data["expected_rule_id"] == rule.id,
        "审核标准已变更，请重新核对",
        409,
    )
    batch = Batch(
        id=uid(),
        number="PR-" + datetime.now().strftime("%Y%m%d") + "-" + uid()[:6].upper(),
        title=title,
        warehouse=warehouse,
        period=period,
        owner=user.id,
    )
    db.add(batch)
    db.flush()
    items = []
    if source_rows is not None:
        v4_sources.prepare_air(rule, (row["input"] for row in source_rows))
        for source in source_rows:
            inp = deepcopy(source["input"])
            items.append(
                {"id": uid(), "input": inp, "result": plan_result(inp, rule, snapshot_id), "decision": None}
            )
    elif snapshot is not None and data.get("use_snapshot_plan", False):
        v4_sources.prepare_air(rule, snapshot.items)
        items = [
            {"id": uid(), "input": deepcopy(i), "result": plan_result(i, rule, snapshot_id), "decision": None}
            for i in snapshot.items
        ]
    releases.unique_materials(row["input"]["material_code"] for row in items)
    ver = Version(id=uid(), batch_id=batch.id, seq=1, snapshot_id=snapshot_id, rule_id=rule.id, items=items)
    db.add(ver)
    db.flush()
    batch.current_id = ver.id
    audit(
        db,
        user,
        "复制为新计划" if copied_from else "新建计划",
        warehouse,
        batch.id,
        ver.id,
        material_after=items,
        title=title,
        **(copied_from or {}),
    )
    warning_count = summary(items)["attention"]
    if warning_count and source_rows is None:
        notify(db, batch, f"{title} 有 {warning_count} 行审核提醒", kind="REMINDER")
    return batch


def patch_items(db, user, version_id, data, *, access=None):
    batch, ver = access or version_access(db, user, version_id, reuse_rows=True)
    editable(user, batch, ver, data.get("revision"))
    undo_before = plan_undo.capture(ver)
    rows = list(ver.items)
    positions = {r["id"]: n for n, r in enumerate(rows)}
    changes = data.get("changes", [])
    demand(isinstance(changes, list) and 0 < len(changes) <= 10000, "请选择要修改的计划行")
    rule = db.get(Rule, ver.rule_id)
    snapshot = db.get(Snapshot, ver.snapshot_id, options=[defer(Snapshot.items)]) if ver.snapshot_id else None
    from .quantities import edited_values

    changed_ids = {c['id'] for c in changes if isinstance(c, dict) and isinstance(c.get('id'), str)}
    v4_sources.prepare_air(rule, (rows[positions[k]]['input'] for k in changed_ids if k in positions))
    applied = []
    for change in changes:
        demand(isinstance(change, dict), "计划行修改格式无效")
        row_id = change.get("id")
        demand(isinstance(row_id, str), "计划行标识无效")
        index = positions.get(row_id)
        demand(index is not None, "计划行不存在", 404)
        row = rows[index]
        values = change.get("values", {})
        demand(isinstance(values, dict), "计划行修改格式无效")
        values = edited_values(row, values)
        demand(set(values) <= set(PLAN_FIELDS), "包含不可编辑的计划字段")
        demand(all(len(str(v)) <= 2000 for v in values.values()), "说明文字过长")
        if "reason_code" in values:
            values = {**values, "reason_code": canonical_reason(values["reason_code"])}
        refs = reference_changes(
            row["input"],
            change.get("reference", {}),
            bool(snapshot and snapshot.net_mode == "COMPONENTS"),
            rule.package,
        )
        governed = set((row["result"].get("master_basis") or {}).get("values", {}))
        locked = governed.intersection(refs)
        demand(not locked, "这些字段由审核标准维护 · " + "、".join(MASTER_FIELDS[k] for k in sorted(locked)))
        values = {**values, **refs}
        different = {k: v for k, v in values.items() if row["input"].get(k) != v}
        for key in different.keys() & {"sea_plan_qty", "air_plan_qty"}:
            old_value = row["input"].get(key)
            new_value = different[key]
            if "%" in str(old_value) or "%" in str(new_value):
                continue
            try:
                old_number = number(old_value)
                if old_number is not None and old_number >= 0 and old_number == number(new_value):
                    del different[key]
            except ValueError:
                pass  # Keep invalid input visible to the quantity checks.
        candidate = {**row["input"], **different}
        for mode in ("sea", "air"):
            if f"{mode}_plan_qty" in different:
                candidate.pop(f"trial_{mode}_qty", None)
        if different.keys() & refs.keys():
            candidate["reference_origin"] = "planner"
        if refs:
            require_current_sales(candidate, rule.package)
        if not different and "reference" not in change:
            continue
        result = plan_result(candidate, rule, ver.snapshot_id)
        if not different and result == row["result"]:
            continue
        applied.append(change)
        # Input and result are replaced. Keep the previous row untouched for undo and audit.
        rows[index] = row = dict(row)
        before = {k: row["input"].get(k) for k in values}
        before_result = row["result"]
        row["decision"] = None
        row["input"] = candidate
        row.pop("submission_override", None)
        row["result"] = result
        row["adjustment"] = {
            "at": now(),
            "before": before,
            "after": deepcopy(values),
            "quantity_before": before_result["quantity_status"],
            "quantity_after": row["result"]["quantity_status"],
            "review_reason": bool(row["input"].get("reason"))
            and any(k in values for k in ("sea_plan_qty", "air_plan_qty")),
        }
    if not applied:
        return {"revision": ver.revision, "summary": version_counts(ver)}
    changed_positions = sorted({positions[change["id"]] for change in applied})
    # Legacy returns can contain projected fields on other lines. Persist all
    # those changes together on the first save, as before.
    if batch.state == "RETURNED":
        ver.items = rows
    else:
        _store_row_updates(db, ver, rows, changed_positions, decisions=False)
    batch.updated_at = now()
    audit(
        db,
        user,
        "修改计划",
        batch.warehouse,
        batch.id,
        ver.id,
        changes=applied,
        material_before=undo_before.rows,
        material_after=rows,
    )
    db.flush()
    plan_undo.record(db, user, ver, undo_before, "修改计划明细")
    if batch.state != "RETURNED" and len(changed_positions) <= 48 and ver.revision != undo_before.revision:
        stage_review_rows(db, ver, undo_before.revision, undo_before.rows, changed_positions, whole_rows=True)
    return {"revision": ver.revision, "summary": version_counts(ver)}


def add_items(db, user, version_id, data):
    batch, ver = version_access(db, user, version_id)
    editable(user, batch, ver, data.get("revision"))
    undo_before = plan_undo.capture(ver)
    sources = plan_sources(db, ver)
    codes = releases.unique_materials(r["input"]["material_code"] for r in ver.items)
    rows = deepcopy(ver.items)
    plans = data.get("items")
    demand(
        isinstance(plans, list) and plans and all(isinstance(i, dict) for i in plans), "请选择要添加的物料"
    )
    demand(len(rows) + len(plans) <= 10000, "单批最多10000行")
    releases.ensure_new_materials(db, batch, (i.get("material_code", "") for i in plans))
    rule = db.get(Rule, ver.rule_id)
    snapshot = db.get(Snapshot, ver.snapshot_id) if ver.snapshot_id else None
    v4_sources.prepare_air(rule, plans)
    from .quantities import FIELDS, check_declaration

    new_inputs = []
    for plan in plans:
        check_declaration(plan)
        # A stock snapshot may include an old plan. A new line never inherits its unfilled side.
        blank = {k for k in FIELDS if plan.get(k) is None or not str(plan[k]).strip()}
        demand(len(blank) < len(FIELDS), "海运计划和空运计划至少填写一项")
        new_inputs.append(plan_input({**plan, **dict.fromkeys(blank, "0")}, sources))
    attach_catalog(db, batch, rows, new_inputs, rule)
    for plan, inp in zip(plans, new_inputs):
        code = inp["material_code"]
        demand(v4_sources.sku(code) not in codes, "同一计划不能重复添加物料：" + code)
        if plan.get("reference"):
            inp.update(
                reference_changes(
                    inp, plan["reference"], bool(snapshot and snapshot.net_mode == "COMPONENTS"), rule.package
                )
            )
            inp["reference_origin"] = "planner"
        require_current_sales(inp, rule.package)
        rows.append(
            {"id": uid(), "input": inp, "result": plan_result(inp, rule, ver.snapshot_id), "decision": None,
             **({"return_feedback": None} if ver.seq > 1 else {})}
        )
        codes.add(v4_sources.sku(code))
    from .quantities import restore_baselines

    restore_baselines(ver, rows[len(undo_before.rows):])
    ver.items = rows
    batch.updated_at = now()
    audit(
        db,
        user,
        "添加计划行",
        batch.warehouse,
        batch.id,
        ver.id,
        count=len(plans),
        material_after=rows[len(undo_before.rows) :],
    )
    db.flush()
    plan_undo.record(db, user, ver, undo_before, "添加物料")
    return {"revision": ver.revision, "summary": summary(rows)}


def delete_items(db, user, version_id, data):
    batch, ver = version_access(db, user, version_id)
    editable(user, batch, ver, data.get("revision"))
    undo_before = plan_undo.capture(ver)
    ids = set(data.get("ids", []))
    demand(ids, "请选择计划行")
    demand(ids <= {row["id"] for row in ver.items}, "所选记录不属于当前版本")
    ver.items = [r for r in ver.items if r["id"] not in ids]
    batch.updated_at = now()
    audit(
        db,
        user,
        "删除计划行",
        batch.warehouse,
        batch.id,
        ver.id,
        ids=list(ids),
        material_before=[r for r in undo_before.rows if r["id"] in ids],
    )
    db.flush()
    plan_undo.record(db, user, ver, undo_before, "删除物料")
    return {"revision": ver.revision}
