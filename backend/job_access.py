"""Resolve job permissions and check completed import inputs."""

from fastapi import HTTPException
from sqlalchemy import select

from . import snapshot_scope
from .db import (
    Batch,
    Job,
    Rule,
    Snapshot,
    Version,
)
from .exceptions import demand
from .import_adjustments import QUANTITY_RECEIPT_VERSION
from .jobs import validated_upload
from .plans import access as plan_access
from .roles import has_role


def import_role(kind):
    return "PLANNER" if kind == "plan" else "REVIEWER"


def job_access(db, user, job_id, *, lock=False):
    if lock:
        from .db import begin_report_snapshot
        begin_report_snapshot(db, will_write=True)
    j = db.get(Job, job_id, with_for_update=lock, populate_existing=lock)
    return check_access(db, user, j)


def poll_job(db, user, job_id):
    """Poll without loading a second copy of the complete plan on every export."""
    from types import SimpleNamespace
    row = db.execute(select(Job.id, Job.user_id, Job.warehouse, Job.kind, Job.state, Job.attempts,
                            Job.error, Job.committed_id, Job.payload["kind"].as_string(),
                            Job.payload["batch_id"].as_string(), Job.payload["version_id"].as_string(),
                            Job.payload["metadata"]["批次"].as_string(), Job.payload["storage_expired"].as_string(),
                            Job.result["filename"].as_string(), Job.result["rows"].as_integer())
                     .where(Job.id==job_id)).first()
    demand(row is not None, "任务不存在", 404)
    if row.kind=="import" and row.state=="DONE":
        return job_access(db, user, job_id)
    j=SimpleNamespace(id=row.id,user_id=row.user_id,warehouse=row.warehouse,kind=row.kind,
                      state=row.state,attempts=row.attempts,error=row.error,committed_id=row.committed_id,
                      payload=dict(kind=row[8],batch_id=row[9],version_id=row[10],metadata={"批次":row[11]},
                                   storage_expired=row[12]),result=dict(filename=row[13],rows=row[14]))
    return check_access(db,user,j)


def check_access(db, user, j):
    demand(j is not None, "任务不存在", 404)
    snapshot_scope.authorize(db, user, j.warehouse)
    published = (
        j.kind == "import"
        and j.payload.get("kind") != "plan"
        and j.committed_id
        and db.get(Snapshot, j.committed_id)
    )
    may_read_published = bool(published and has_role(user, "REVIEWER"))
    demand(j.user_id == user.id or has_role(user, "ADMIN") or may_read_published, "没有该文件任务权限", 403)
    if j.kind == "export" or j.payload.get("kind") == "plan":
        batch_id = j.payload.get("batch_id")
        version_id = j.payload.get("version_id") or (j.committed_id if j.kind == "import" else None)
        # Older exports can retain the batch number only.
        number = (j.payload.get("metadata") or {}).get("批次") if j.kind == "export" else None
        if not batch_id and version_id:
            batch_id = db.scalar(select(Version.batch_id).where(Version.id == version_id))
        elif not batch_id and number:
            batch_id = db.scalar(select(Batch.id).where(Batch.number == number))
        if batch_id:
            batch = plan_access.batch_access(db, user, batch_id)
            demand(batch.warehouse == j.warehouse, "计划国家已更正，请重新导入或导出", 409)
        else:
            unbound_upload = j.kind == "import" and not version_id
            demand(unbound_upload and j.user_id == user.id, "无法确认该文件的计划权限", 403)
    if j.payload.get("storage_expired"):
        raise HTTPException(410, "导出文件已过期，请重新导出。" if j.kind == "export" else "检查文件已过期，请重新上传。")
    return j


def checked_import_result(db, job):
    result = job.result
    if (
        job.payload["kind"] == "plan"
        and not job.committed_id
        and not (
            result.get("plan_quantities_checked")
            and result.get("plan_adjustments_checked")
            and result.get("quantity_receipt_version") == QUANTITY_RECEIPT_VERSION
        )
    ):
        # Re-read the archived upload; old previews did not retain the user's adjustment cells.
        try:
            rule_id = job.payload.get("validation_rule_id")
            rule = db.get(Rule, rule_id) if rule_id else None
            checked = validated_upload(job.payload, rule.package if rule else None)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(422, "请重新上传该计划文件以核对申报数量和调整后计划") from exc
        job.result = {**result, **checked}
    return job.result
