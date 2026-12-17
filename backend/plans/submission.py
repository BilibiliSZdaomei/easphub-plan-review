"""Submit a draft and capture the exact warnings and rule used."""

from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from .. import releases
from ..db import Rule, User, Version, audit, now
from ..exceptions import confirmation, demand, warning_record
from ..review_recipients import submission_audience
from ..rules import fingerprint
from .access import editable, version_access
from .calculation import check_submission_inputs, plan_result
from .notifications import workflow_notice


def submit(db, user, version_id, data):
    batch, ver = version_access(db, user, version_id)
    editable(user, batch, ver, data.get("revision"))
    previous_rows = ver.items
    demand(bool(ver.items), "请先添加或导入计划")
    recipient, audience = submission_audience(db, batch, ver, data)
    if recipient == "all" and "pool_hash" in data:
        demand(data["pool_hash"] == fingerprint(sorted(audience)), "本仓复审人员已变化，请重新核对", 409)
    rows = deepcopy(ver.items)
    rule = db.get(Rule, ver.rule_id)
    demand(rule.state in ("PUBLISHED", "DISABLED"), "必须选择已发布审核标准")
    releases.ensure_new_materials(db, batch, (r["input"]["material_code"] for r in rows))
    from ..v4_sources import prepare_air
    from .quantities import first_submission, restore_baselines

    prepare_air(rule, (row["input"] for row in rows))
    restore_baselines(ver, rows)
    check_submission_inputs(rows, rule.package)
    for row in rows:
        first_submission(row)
        row["result"] = plan_result(row["input"], rule, ver.snapshot_id)
        row.pop("submission_override", None)
    report = confirmation(rows, "submit", ver.revision, all_rows=True)
    at = now()
    record = warning_record(data, report, user, at)
    warnings = {entry["id"]: entry["issues"] for entry in report["rows"]}
    for row in rows:
        if row["id"] in warnings:
            row["submission_override"] = {**record, "issues": warnings[row["id"]]}
    if ver.seq > 1:
        from ..review_workflow import responses

        prior = db.scalar(select(Version).where(Version.batch_id == batch.id, Version.seq == ver.seq - 1))
        if prior:
            outcomes = {line["id"]: line["kind"] for line in responses(prior, ver)}
            for row in rows:
                row["return_response"] = outcomes.get(row["id"])
    ver.items = rows
    ver.state = "SUBMITTED"
    ver.submitted_at = at
    batch.state = "SUBMITTED"
    batch.updated_at = at
    # Freeze the projected legacy draft even when calculation reproduces it exactly.
    flag_modified(ver, "items")
    audit(
        db,
        user,
        "提交复审",
        batch.warehouse,
        batch.id,
        ver.id,
        input_hash=fingerprint(rows),
        rule_id=ver.rule_id,
        material_before=previous_rows,
        material_after=rows,
        include_unchanged=True,
        notification_recipient=recipient,
        notification_audience=audience,
        notification_recipient_name=db.scalar(select(User.name).where(User.id == recipient))
        if recipient != "all"
        else None,
        snapshot_id=ver.snapshot_id,
        warning_rows=report["affected_count"],
        issue_hash=report["issue_hash"],
        reason=record["reason"],
    )
    workflow_notice(
        db,
        batch,
        ver,
        user,
        "RESUBMITTED" if ver.seq > 1 else "SUBMITTED",
        batch.title + " 已提交，等待复审",
        audience,
        attention_count=report["affected_count"],
    )
    db.flush()
    return {"id": batch.id, "version_id": ver.id, "state": batch.state, "revision": ver.revision}
