"""Verify the exact plan upload when a corrected plan retains an original workbook."""
from sqlalchemy import select

from .db import Audit, Job, Version


def workbook_scope(db, warehouse, batch_id, job_id):
    """Keep normal scope for stock files. A plan workbook must trace to this plan or its copy source."""
    if not batch_id:
        return warehouse
    record = db.execute(select(Job.warehouse, Version.batch_id).join(
        Version, Job.committed_id == Version.id).where(
        Job.id == job_id, Job.kind == "import", Job.payload["kind"].as_string() == "plan",
        Job.warehouse != warehouse)).first()
    if not record:
        return warehouse
    # Both the import binding and the recorded warehouse change must be on the same lineage.
    seen = set()
    changed = False
    while batch_id and batch_id not in seen:
        seen.add(batch_id)
        changed = changed or db.scalar(select(Audit.id).where(
            Audit.batch_id == batch_id, Audit.action == "更正计划国家",
            Audit.detail["old_warehouse"].as_string() == record.warehouse).limit(1)) is not None
        if batch_id == record.batch_id:
            return record.warehouse if changed else warehouse
        batch_id = db.scalar(select(Version.batch_id).join(
            Audit, Audit.detail["source_version_id"].as_string() == Version.id).where(
            Audit.batch_id == batch_id, Audit.action == "复制为新计划").limit(1))
    return warehouse
