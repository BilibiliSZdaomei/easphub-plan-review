"""Planner quantities. The rule engine, ledgers and releases always consume input.

Original and previous submissions are immutable display baselines. Never copy a
reviewer's proposal into either the declared quantities or those baselines.
"""
from sqlalchemy import select
from sqlalchemy.orm import object_session

from ..exceptions import demand
from ..numbers import number, serial

MODES = ("sea", "air")
FIELDS = ("sea_plan_qty", "air_plan_qty")
ADJUSTED = ("adjusted_plan", "adjusted_air")


def pair(item):
    return [item.get(field) for field in FIELDS]


def declaration_errors(item, *, allow_negative=False):
    """Match blocking import errors, leaving other source warnings reviewable."""
    errors = []
    for key, label in zip(FIELDS, ("海运", "空运")):
        raw = item.get(key)
        if any(mark in str(raw) for mark in ("%", "％")):
            errors.append({"field": key, "message": f"{label}计划量不能使用百分比"})
            continue
        try:
            qty = number(raw)
        except ValueError:
            continue
        if not allow_negative and qty is not None and qty < 0:
            errors.append({"field": key, "message": f"{label}计划量不能为负数"})
    return errors


def check_declaration(item, *, allow_negative=False):
    for error in declaration_errors(item, allow_negative=allow_negative):
        demand(False, f"{item.get('material_code', '')} {error['message']}")


def same(a, b):
    if a == b:
        return True
    if any(mark in str(value) for value in (a, b) for mark in ("%", "％")):
        return False
    try:
        return number(a) == number(b)
    except ValueError:
        return False


def planner_values(row):
    """The two independent replacements. A zero is a quantity, never a fallback."""
    current = pair(row["input"])
    revision = row["quantity_revision"]
    result = []
    for side, (original, value) in enumerate(zip(revision["original"], current)):
        # E.g. 0 → 2 → 0. The cancellation must stay visible on the next
        # return, in filters and in the exported adjustment cell.
        changed = not same(original, value) or any(
            not same(entry[side + 1], value) for entry in revision["history"]
        )
        result.append(value if changed else None)
    return tuple(result)


def first_submission(row):
    if "quantity_revision" not in row:
        row["quantity_revision"] = {"original": pair(row["input"]), "history": []}


def next_round(row, seq):
    first_submission(row)
    revision = row["quantity_revision"]
    # One small entry per submitted version. Keep historical versions untouched.
    revision["history"].append([seq, *pair(row["input"])])


def historical_baselines(db, batch_id, before, codes):
    """Recover old drafts from submitted versions only, never from suggestions."""
    from ..db import Version

    if not codes or db is None or before < 2:
        return {}
    history = {}
    versions = select(Version.seq, Version.items).where(
        Version.batch_id == batch_id, Version.seq < before
    ).order_by(Version.seq)
    for seq, items in db.execute(versions):
        for item in items:
            key = item["input"]["material_code"].casefold()
            if key in codes:
                values = pair(item["input"])
                entry = history.setdefault(key, {"original": values, "history": []})
                entry["history"].append([seq, *values])
    return history


def restore_baselines(version, rows):
    """Also covers re-adding a removed SKU and drafts created by older releases."""
    if version.seq < 2:
        return
    missing = {r["input"]["material_code"].casefold() for r in rows if "quantity_revision" not in r}
    if not missing:
        return
    history = historical_baselines(object_session(version), version.batch_id, version.seq, missing)
    for row in rows:
        key = row["input"]["material_code"].casefold()
        if key in history:
            row["quantity_revision"] = history[key]


def project_submitted(version, rows):
    """For pre-upgrade versions derive display-only baselines, never rewrite signed items."""
    if version.state == "DRAFT" or all("quantity_revision" in row for row in rows):
        return rows
    projected = [dict(row) for row in rows]
    restore_baselines(version, projected)
    for row in projected:
        first_submission(row)
    return projected


def edited_values(row, values):
    """Map named revision controls and legacy quantity edits onto effective inputs."""
    revision = row.get("quantity_revision")
    changed = dict(values)
    for idx, (field, key) in enumerate(zip(FIELDS, ADJUSTED)):
        if key in changed:
            demand(revision and revision["history"], "只有退回的已申报物料可以调整数量")
            demand(field not in changed, "请勿同时修改原计划和调整后数量")
            raw = changed.pop(key)
            # Explicit null is the per-mode restore-original action.
            changed[field] = raw if raw is not None else (revision["original"][idx] or "0")
        if field in changed and revision and revision["history"]:
            raw = changed[field]
            try:
                qty = number(raw)
            except ValueError:
                qty = None
            demand(qty is not None and qty >= 0 and "%" not in str(raw),
                   "调整后数量请填非负数，取消请填 0，恢复原计划请使用恢复按钮")
            changed[field] = serial(qty)
    # First-round drafts can save a negative value for correction. Submission cannot.
    check_declaration({**changed, "material_code": row["input"]["material_code"]}, allow_negative=True)
    return changed


def apply_reimport(inp, previous, revision, plan, positions):
    """A blank preserves the last saved mode. A supplied revision always wins.

    Legacy files without a revision column can still send a changed quantity.
    Replaying the original amount must not roll back a later correction.
    """
    for idx, (field, mode) in enumerate(zip(FIELDS, MODES)):
        key = f"trial_{mode}_qty"
        supplied = plan["source_values"].get(key)
        declared = plan["source_values"].get(field)
        original = revision["original"][idx]
        current = previous.get(field) if previous is not None else revision["history"][-1][idx + 1]
        if supplied not in (None, ""):
            current = supplied
        elif declared not in (None, "") and not same(declared, original) and not same(declared, current):
            label = "海运" if idx == 0 else "空运"
            demand(key not in positions,
                   f"{inp['material_code']} 原{label}计划已锁定，请把新数量填入{label}调整后数量")
            current = declared
        inp[field] = current
        inp.pop(key, None)
        for group in ("source_formulas", "plan_source_formulas"):
            if inp.get(group):
                inp[group] = {k:v for k,v in inp[group].items() if k != field}
