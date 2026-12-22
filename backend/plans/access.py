"""Scoped reads and locks for a single plan version. Keep projection and full edit paths separate."""

from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.orm import defer
from sqlalchemy.orm.attributes import set_committed_value

from ..auth import role, scope
from ..db import Batch, User, Version, Warehouse, begin_report_snapshot
from ..exceptions import demand
from ..periods import period_info
from ..plan_visibility import TRASHED, visible_batch_filter
from ..review_recipients import eligible_reviewer, prior_owners
from ..return_feedback import project_rows
from ..version_rows import hydrate_read_rows, read_snapshot
from .counts import summary, version_counts
from .names import can_rename


def batch_access(db, user, batch_id):
    batch = db.get(Batch, batch_id)
    demand(batch is not None and batch.state != TRASHED, "计划不存在或已移入回收站", 404)
    scope(user, batch.warehouse)
    if batch.owner != user.id:
        allowed = db.scalar(select(Batch.id).where(Batch.id == batch.id, visible_batch_filter(db, user)))
        demand(allowed is not None, "没有该计划的访问权限", 403)
    return batch


def reopen_legacy_rejections(batch, version):
    """Older returned drafts carried the previous rejection as a current decision."""
    if version.state != "DRAFT":
        from .quantities import project_submitted

        projected = project_submitted(version, version.items)
        if projected is not version.items:
            set_committed_value(version, "items", projected)
        return
    if batch.state != "RETURNED" or batch.current_id != version.id:
        return
    if not any(
        "return_response" in row or ("quantity_revision" not in row and version.seq > 1)
        or (row.get("decision") or {}).get("status") in ("REJECTED", "RETURNED") for row in version.items
    ):
        return
    from .quantities import restore_baselines

    rows = deepcopy(version.items)
    restore_baselines(version, rows)
    for row in rows:
        # A previous response belongs to its submitted version, not the next draft.
        row.pop("return_response", None)
        decision = row.get("decision") or {}
        if decision.get("status") in ("REJECTED", "RETURNED"):
            row.pop("updated_return_trial", None)
            row.update(
                previous_decision=decision,
                decision=None,
                return_requested=True,
                return_reason=decision.get("reason") or "",
            )
    # Project the editable draft on read. The next saved edit or submission persists it.
    set_committed_value(version, "items", rows)
    set_committed_value(version, "row_counts", summary(rows))


def project_feedback(db, version):
    if version.seq > 1:
        rows = project_rows(db, version, version.items, snapshot=read_snapshot(db, version))
        if rows is not version.items:
            set_committed_value(version, "items", rows)


def read_projection(db, user, version_id, *, rows):
    """Authorize a read without fetching the plan body, timestamps or summary."""
    begin_report_snapshot(db)
    # On SQLite, even selecting columns stored after a large JSON value can walk
    # its overflow pages. Most lookups only need the version header and rule.
    version = db.get(
        Version,
        version_id,
        options=[
            defer(Version.items),
            defer(Version.row_counts),
            defer(Version.created_at),
            defer(Version.reviewer_id),
            defer(Version.reviewer_name),
            defer(Version.submitted_at),
            defer(Version.finalized_at),
        ],
    )
    demand(version is not None, "版本不存在", 404)
    batch = batch_access(db, user, version.batch_id)
    if rows:
        hydrate_read_rows(db, [version])
        reopen_legacy_rejections(batch, version)
        project_feedback(db, version)
    return batch, version


def version_access(db, user, version_id, lock=True, *, reuse_rows=False):
    query = select(Version).where(Version.id == version_id)
    if reuse_rows:
        begin_report_snapshot(db, will_write=lock)
        query = query.options(defer(Version.items))
    version = db.scalar(query.with_for_update() if lock else query)
    demand(version is not None, "版本不存在", 404)
    batch = batch_access(db, user, version.batch_id)
    if reuse_rows:
        hydrate_read_rows(db, [version], locked=lock)
    reopen_legacy_rejections(batch, version)
    if not lock:
        project_feedback(db, version)
    return batch, version


def editable(user, batch, version, revision):
    role(user, "PLANNER")
    demand(batch.owner == user.id, "只有当前计划负责人可以修改", 403)
    demand(
        version.state == "DRAFT" and batch.current_id == version.id,
        "已提交版本不可修改，请在退回后的新草稿中处理",
        409,
    )
    demand(revision == version.revision, "计划已被其他页面更新，请刷新后比较修改", 409)


def batch_json(db, batch, user=None):
    version = db.scalar(
        select(Version)
        .options(defer(Version.items))
        .where(Version.batch_id == batch.id, Version.id == batch.current_id)
    )
    result = batch_summary(
        batch,
        version,
        db.get(User, batch.owner).name,
        db.get(Warehouse, batch.warehouse).name,
        assignment(db, batch, version),
    )
    if user is not None:
        result["can_rename"] = can_rename(user, batch, version)
    return result


def batch_summary(batch, version, owner_name, warehouse_name, reviewer):
    counts = version_counts(version)
    if batch.state == "RETURNED" and (counts.get("rejected") or counts.get("return_marked")):
        reopen_legacy_rejections(batch, version)
        counts = version_counts(version)
    return {
        "id": batch.id,
        "number": batch.number,
        "title": batch.title,
        "warehouse": batch.warehouse,
        "warehouse_name": warehouse_name,
        "period": batch.period,
        "period_info": period_info(batch.period, strict=False),
        "owner": batch.owner,
        "owner_name": owner_name,
        "state": batch.state,
        "current_id": batch.current_id,
        **reviewer,
        "version": version.seq,
        "revision": version.revision,
        "summary": counts,
        "created_at": batch.created_at,
        "updated_at": batch.updated_at,
    }


ACTIVE_REVIEW_STATES = ("SUBMITTED", "IN_REVIEW")


def assignment(db, batch, ver):
    reviewer = (
        db.get(User, ver.reviewer_id) if ver.reviewer_id and ver.state in ACTIVE_REVIEW_STATES else None
    )
    return effective_assignment(batch, ver, reviewer)


def effective_assignment(batch, ver, reviewer):
    # A disabled reviewer or a removed warehouse permission must not strand an active plan.
    if ver.reviewer_id and ver.state in ACTIVE_REVIEW_STATES and not eligible_reviewer(reviewer, batch, check_previous=False):
        return {"reviewer_id": None, "reviewer_name": None}
    return {"reviewer_id": ver.reviewer_id, "reviewer_name": ver.reviewer_name}


def review_access(db, user, version_id, revision, *, require_claim=True, decision_edit=False):
    role(user, "REVIEWER")
    batch, ver = version_access(db, user, version_id, reuse_rows=decision_edit)
    demand(user.id != batch.owner and user.id not in prior_owners(db, batch), "不能审批自己创建或负责过的计划", 403)
    demand(ver.state in ACTIVE_REVIEW_STATES and batch.current_id == ver.id, "当前版本不在复审中", 409)
    demand(revision == ver.revision, "复审内容已更新，请刷新后重试", 409)
    if require_claim:
        demand(ver.reviewer_id == user.id, "请由当前领取人办理复审", 403)
    return batch, ver
