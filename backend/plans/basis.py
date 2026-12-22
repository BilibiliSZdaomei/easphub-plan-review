"""Preview and apply the same rule or source snapshot change."""

from copy import deepcopy

from .. import plan_undo, snapshot_scope, v4_sources
from ..db import (
    Rule,
    Snapshot,
    audit,
    now,
)
from ..exceptions import demand
from .access import editable, version_access
from .calculation import active_rule, material_index, plan_result
from .counts import summary


def basis_candidate(db, user, version_id, data, lock=False):
    """Prepare exactly the rows a basis change will save, without changing state."""
    batch, ver = version_access(db, user, version_id, lock=lock)
    editable(user, batch, ver, data.get("revision"))
    rule = db.get(Rule, data.get("rule_id", ver.rule_id))
    snapshot_id = data.get("snapshot_id", ver.snapshot_id)
    snapshot = db.get(Snapshot, snapshot_id) if snapshot_id else None
    demand(
        rule is not None
        and (rule.state == "PUBLISHED" or (rule.state == "DISABLED" and rule.id == ver.rule_id)),
        "请选择已发布规则",
    )
    allowed_rule = active_rule(db, batch.warehouse)
    demand(rule.id in (ver.rule_id, allowed_rule.id), "该规则没有绑定当前仓库")
    if snapshot_id is None or snapshot_id == ver.snapshot_id:
        demand(snapshot is not None or ver.snapshot_id is None, "请选择本仓快照")
        v4_sources.prepare_air(rule, (row["input"] for row in ver.items))
        rows = deepcopy(ver.items)
        for row in rows:
            result = plan_result(row["input"], rule, ver.snapshot_id)
            if ver.rule_id == rule.id and row["result"] == result:
                continue
            row["result"] = result
            row["decision"] = None
            row.pop("submission_override", None)
        return batch, ver, rule, snapshot, rows
    demand(snapshot_scope.applicable(db, snapshot, batch.warehouse), "请选择本仓快照")
    sources = material_index(snapshot.items)
    v4_sources.prepare_air(rule, (sources.get(v4_sources.sku(row["input"]["material_code"]), {}) for row in ver.items))
    rows = deepcopy(ver.items)
    for row in rows:
        old = row["input"]
        key = v4_sources.sku(old["material_code"])
        demand(key in sources, "新快照缺少物料：" + old["material_code"])
        inp = deepcopy(sources[key])
        inp["material_code"] = old["material_code"]
        inp.update(
            {k: old.get(k) for k in ("sea_plan_qty", "air_plan_qty", "reason", "reason_code", "air_reason")}
        )
        for key in ("plan_source", "plan_source_formulas"):
            if key in old:
                inp[key] = deepcopy(old[key])
        row["input"] = inp
        row["result"] = plan_result(inp, rule, snapshot.id)
        row["decision"] = None
        row.pop("submission_override", None)
    return batch, ver, rule, snapshot, rows


def preview_basis(db, user, version_id, data):
    from ..comparison import compare_items

    batch, ver, rule, snapshot, rows = basis_candidate(db, user, version_id, data)
    changes = compare_items(ver.items, rows)
    return {
        "revision": ver.revision,
        "snapshot": {
            "id": snapshot.id,
            "name": snapshot.name,
            "as_of": snapshot.as_of,
            "basis": snapshot.basis,
            "net_mode": snapshot.net_mode,
        }
        if snapshot
        else None,
        "rule": {"id": rule.id, "name": rule.name},
        "total": len(rows),
        "affected_count": len(changes["items"]),
        "quantity_changed_count": changes["summary"]["quantity_changed"],
        "data_changed_count": changes["summary"]["data_changed"],
        "before_summary": summary(ver.items),
        "after_summary": summary(rows),
        "items": changes["items"],
    }


def switch_basis(db, user, version_id, data):
    batch, ver, rule, snapshot, rows = basis_candidate(db, user, version_id, data, lock=True)
    undo_before = plan_undo.capture(ver)
    if (
        ver.rule_id == rule.id
        and ver.snapshot_id == (snapshot.id if snapshot else None)
        and ver.items == rows
    ):
        return {"revision": ver.revision}
    audit(
        db,
        user,
        "切换计算依据",
        batch.warehouse,
        batch.id,
        ver.id,
        old_rule=ver.rule_id,
        new_rule=rule.id,
        old_snapshot=ver.snapshot_id,
        new_snapshot=snapshot.id if snapshot else None,
        material_before=undo_before.rows,
        material_after=rows,
        include_unchanged=True,
    )
    ver.items = rows
    ver.rule_id = rule.id
    ver.snapshot_id = snapshot.id if snapshot else None
    batch.updated_at = now()
    db.flush()
    plan_undo.record(db, user, ver, undo_before, "更换计算依据")
    return {"revision": ver.revision}
