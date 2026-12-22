"""Apply import selections to an isolated draft before commit."""

from copy import deepcopy

from fastapi import HTTPException

from .. import releases, v4, v4_sources
from ..adapters import PLAN_QUANTITIES
from ..comparison import IMPORT_METADATA, changed_fields
from ..db import (
    Rule,
    uid,
)
from ..exceptions import demand
from ..plan_reference_excel import attach_catalog
from ..import_adjustments import available_adjustments, selected_adjustments
from ..plans import calculation as plan_calculation
from ..rules import is_v3_1130
from .quantities import apply_reimport, historical_baselines


def prepare_plan_import(db, batch, ver, j, result, data):
    """Stage exactly the rows to be committed. Owned by the request, never mutate the old version."""
    if j.payload.get("version_id") and j.payload.get("validation_rule_id"):
        demand(j.payload["validation_rule_id"] == ver.rule_id, "草稿标准已变更，请重新上传并检查文件", 409)
    full = result.get("plan_format") in ("legacy", "v2", "v3")
    mode = data.get("mode", "replace")
    demand(
        mode in ("replace", "update_quantities") and not (full and mode == "update_quantities"),
        "导入方式与文件不符",
    )
    update = mode == "update_quantities"
    sources = None if full else plan_calculation.plan_sources(db, ver)
    rows = []
    rule = db.get(Rule, ver.rule_id)
    if full and result["items"] and result["items"][0].get("source_schema") in v4.WORKBOOK_SCHEMAS:
        demand(rule.package.get("model") == "V4", "这是 V4 模板，请先在草稿中更换计算依据为 V4。")
    if full and result["items"] and result["items"][0].get("source_schema") == "V3-1130":
        demand(is_v3_1130(rule.package), "这是 1130 模板。请先在草稿中更换计算依据为 1130，再导入。")
    released_codes = {row["input"]["material_code"].casefold() for _, row in releases.release_rows(db, batch)}
    pending_input = [
        item for item in result["items"] if item["material_code"].casefold() not in released_codes
    ]
    skipped = len(result["items"]) - len(pending_input)
    demand(pending_input or not skipped, "文件中的物料均已放行，当前修改稿已保留")
    choices = available_adjustments(result, released_codes)
    returned = ver.seq > 1
    try:
        # Returned workbooks are instructions from the planner. Never offer a
        # second choice which can discard an adjustment in the reviewed file.
        def selection(transport):
            selected = data.get(f"adjusted_{transport}_rows")
            if not returned:
                return selected
            field = "adjusted" if transport == "sea" else "adjusted_air"
            rows = [c["row"] for c in choices if field in c]
            if selected is not None and (not isinstance(selected, list) or
                                         any(type(x) is not int for x in selected) or
                                         sorted(selected) != sorted(rows)):
                raise ValueError("退回稿自动采用调整后数量，请刷新后重新导入")
            return rows

        by_mode = {transport: selected_adjustments(choices, selection(transport), transport)
                   for transport in ("sea", "air")}
        adopted = set(by_mode["sea"]) | set(by_mode["air"])
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    releases.unique_materials(row["input"]["material_code"] for row in ver.items)
    previous = {row["input"]["material_code"]: row for row in ver.items}
    by_code = {k.casefold(): r for k, r in previous.items()}
    codes = {plan["material_code"].casefold() for plan in pending_input}
    demand(len(codes) == len(pending_input), "物料号重复，请合并同一物料后再上传")
    reference_book = next((r["input"]["reference_book"] for r in ver.items if r["input"].get("reference_book")), None)
    if result.get("full_catalog"):
        reference_book = {"job_id": j.id, "sha256": result["file_hash"]}
    # Re-adding a removed SKU must apply blank revision cells against its last
    # submission before calculating stock. Never revive deleted approvals or notes.
    missing = codes - by_code.keys()
    history = historical_baselines(db, batch.id, ver.seq, missing)
    # Resolve each new SKU against the same private workbook as a manual addition.
    # Do this once per file and keep parsed job data untouched for previews and retries.
    additions = {}
    if not full and reference_book and v4.is_v4(rule.package):
        additions = {code: {"material_code": code} for code in missing}
        attach_catalog(db, batch, ver.items, list(additions.values()), rule)
    v4_sources.prepare_air(rule, pending_input)
    for plan in pending_input:
        key_code = plan["material_code"].casefold()
        old = by_code.get(key_code, {})
        baseline = old.get("quantity_revision") or history.get(key_code)
        if not baseline:
            demand(any(plan["source_values"].get(k) not in (None, "") for k in PLAN_QUANTITIES),
                   f"{plan['material_code']} 首次申报须填写海运计划或空运计划")
        imported_formulas = dict(plan.get("source_formulas") or {})
        if full:
            inp = {**deepcopy(plan), "reference_origin": "plan_file"}
            plan_calculation.require_current_sales(inp, rule.package, plan["source"]["row"])
            for key in ("reason_code", "reason", "air_reason"):
                if key in old.get("input", {}) and not (
                    key == "reason" and plan.get("source_schema") in v4.WORKBOOK_SCHEMAS and plan.get("reason")
                ):
                    inp[key] = old["input"][key]
        else:
            inp = plan_calculation.plan_input(plan, sources, replace_plan=True, previous=old.get("input"))
            if update and old:
                prior_input = old["input"]
                for key in PLAN_QUANTITIES:
                    if plan["source_values"].get(key) in (None, "") and plan[key] == "0":
                        inp[key] = prior_input.get(key, "0")
                        prior_formula = prior_input.get("plan_source_formulas", {}).get(key)
                        if prior_formula:
                            imported_formulas[key] = {
                                **prior_formula,
                                "source": prior_formula.get("source") or prior_input.get("plan_source"),
                            }
                for key in ("reason", "reason_code", "air_reason"):
                    if not plan.get(key) and old["input"].get(key):
                        inp[key] = old["input"][key]
        inp["plan_source"] = {**plan["source"], "job_id": j.id, "sha256": result["file_hash"]}
        source_row = plan["source"]["row"]
        for transport, title in (("sea", "调整后计划"), ("air", "空运调整后数量")):
            trial_key = f"trial_{transport}_qty"
            supplied = plan["source_values"].get(trial_key)
            if not returned and supplied is not None and source_row not in by_mode[transport]:
                # A declined revision must never contribute to the displayed order total.
                inp.pop(trial_key, None)
            elif supplied is not None and not full and rule.package.get("model") == "V4":
                inp[trial_key] = supplied
            elif not full and plan["source_values"].get(f"{transport}_plan_qty") not in (None, ""):
                inp.pop(trial_key, None)
            if source_row in by_mode[transport]:
                key = f"{transport}_plan_qty"
                inp[key] = by_mode[transport][source_row]
                inp["plan_source"][transport + "_column"] = title
                imported_formulas.pop(key, None)
                if full and inp.get("source_formulas"):
                    inp["source_formulas"].pop(key, None)
        if full:
            inp["source"] = dict(inp["plan_source"])
        inp.pop("plan_source_formulas", None)
        if imported_formulas:
            inp["plan_source_formulas"] = imported_formulas
        if old:
            prior = old["input"]
            inp["material_code"] = prior["material_code"]
            if v4.is_v4(rule.package):
                v4_sources.carry_plan_references(inp, prior)
        elif additions:
            v4_sources.carry_plan_references(inp, additions[key_code])
        if reference_book and v4.is_v4(rule.package):
            previous_ref = (old.get("input") or additions.get(key_code, {})).get("reference_book")
            inp["reference_book"] = reference_book if full else previous_ref or reference_book
        if baseline:
            apply_reimport(inp, old.get("input"), baseline, plan, result.get("field_positions", {}))
        row = {
            "id": old.get("id") or uid(),
            "input": inp,
            "result": plan_calculation.plan_result(inp, rule, ver.snapshot_id),
            "decision": None,
        }
        if old.get("decision"):
            if not changed_fields(old["input"], inp, IMPORT_METADATA) and not changed_fields(
                old["result"], row["result"], ("input_hash", "precision_version")
            ):
                row["decision"] = deepcopy(old["decision"])
        if baseline:
            row["quantity_revision"] = baseline
        for key in ("return_requested", "return_reason", "previous_decision"):
            if old.get(key):
                row[key] = old[key]
        # Only trust the existing server-side row, never worksheet feedback cells.
        if "return_feedback" in old or (not old and ver.seq > 1):
            row["return_feedback"] = old.get("return_feedback")
        rows.append(row)
    if update:
        imported = {row["input"]["material_code"]: row for row in rows}
        rows = [imported.pop(code, old) for code, old in previous.items()] + list(imported.values())
        demand(len(rows) <= 10000, "单批最多10000行")
    return rows, full, mode, skipped, choices, adopted
