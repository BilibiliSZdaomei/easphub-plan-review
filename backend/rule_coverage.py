"""Supplementary local-snapshot evidence, separate from the selected publication proof."""

from sqlalchemy import select

from . import v4, v4_sources
from .db import Snapshot, Warehouse
from .markets import applies_to, rule_scopes
from .plans.calculation import active_rule, plan_result
from .rules import calculate


def signature(result):
    return tuple(
        result.get(k)
        for k in (
            "quantity_status",
            "review_mode",
            "data_status",
            "delay_replenishment",
            "turnover_warning",
            "lower",
            "upper",
            "manual_flags",
            "large_value_flag",
            "sales_trend",
            "air_allowed",
            "audit_abc",
            "override",
            "advice",
        )
    )


def coverage(db, user, rule, package=None):
    """Do not extrapolate a regional test sheet to warehouses with no local snapshot."""
    result = []
    package = package or rule.package
    compatible = v4.is_v4(package)
    locations = db.scalars(
        select(Warehouse).where(Warehouse.code.in_(user.warehouses)).order_by(Warehouse.code)
    )
    for w in locations:
        if not applies_to(rule.scope, rule.scope_code, w):
            continue
        baseline = active_rule(db, w.code, required=False)
        scopes = rule_scopes(w)
        row = {
            "warehouse": w.code,
            "state": "missing",
            "rows": None,
            "changed": None,
            "direction": None,
            "examples": [],
        }
        result.append(row)
        if baseline and scopes.index((baseline.scope, baseline.scope_code)) < scopes.index(
            (rule.scope, rule.scope_code)
        ):
            row.update(state="overridden")
            continue
        snap = db.scalar(
            select(Snapshot)
            .where(Snapshot.warehouse == w.code)
            .order_by(Snapshot.as_of.desc(), Snapshot.created_at.desc(), Snapshot.id.desc())
            .limit(1)
        )
        if not snap or not snap.items:
            continue
        row.update(state="tested", rows=len(snap.items), date=snap.as_of, changed=0, direction=0)
        for candidate in (baseline, rule):
            v4_sources.prepare_air(candidate, snap.items)
        for item in snap.items:
            before = plan_result(item, baseline, snap.id) if baseline else {}
            lookup = v4_sources.basis(item, rule) if compatible else None
            after = calculate(item, package, lookup=lookup)
            if signature(before) != signature(after):
                row["changed"] += 1
                old, new = before.get("quantity_status"), after.get("quantity_status")
                if old != new:
                    row["direction"] += 1
                if len(row["examples"]) < 3:
                    row["examples"].append({"code": item["material_code"], "before": old, "after": new})
    return result
