"""Change the batch label independently of line edits, approvals and review timing."""
from sqlalchemy import select

from ..db import Batch, Version, audit
from ..exceptions import demand
from ..plan_visibility import TRASHED
from ..roles import has_role


def can_rename(user, batch, version):
    if batch.state == TRASHED or batch.current_id != version.id:
        return False
    if has_role(user, "ADMIN"):
        # The admin index also covers warehouses whose plan contents are out of scope.
        return True
    return (has_role(user, "PLANNER") and user.id == batch.owner and batch.warehouse in user.warehouses
            and batch.state in ("DRAFT", "RETURNED") and version.state == "DRAFT" and not version.submitted_at)


def rename(db, user, batch_id, data):
    current_id = data.get("current_id")
    original = data.get("expected_title")
    title = data.get("title")
    demand(isinstance(current_id, str) and current_id and isinstance(original, str),
           "请刷新计划后再修改名称")
    demand(isinstance(title, str) and 1 <= len(title.strip()) <= 120
           and all(ord(c) >= 32 and not 127 <= ord(c) <= 159 and c not in "\u2028\u2029" for c in title),
           "计划名称须为 1 至 120 个字符，不能包含换行或控制字符")
    title = title.strip()

    # Lock in the same order as submission and recycling. Never fetch the items JSON.
    version = db.execute(select(Version.id, Version.state, Version.submitted_at).where(
        Version.batch_id == batch_id, Version.id == current_id).with_for_update()).first()
    batch = db.scalar(select(Batch).where(Batch.id == batch_id).with_for_update())
    demand(batch and batch.state != TRASHED, "计划不存在或已移入回收站", 404)
    if not has_role(user, "ADMIN"):
        demand(batch.owner == user.id and batch.warehouse in user.warehouses,
               "只有当前计划负责人或管理员可以修改名称", 403)
    demand(version and batch.current_id == version.id, "计划版本已变化，请刷新后再修改名称", 409)
    demand(can_rename(user, batch, version), "计划已提交或已结束，只有管理员可以修改名称", 403)
    demand(batch.title == original, "其他人已修改计划名称，请刷新后核对", 409)
    demand(data.get("expected_warehouse", batch.warehouse) == batch.warehouse, "计划国家已更正，请刷新后核对", 409)
    if title != original:
        # updated_at drives review reminders. A label change must not postpone them
        # or advance Version.revision and detach the current undo/redo history.
        batch.title = title
        audit(db, user, "修改计划名称", batch.warehouse, batch.id, version.id,
              old_title=original, new_title=title,
              actor_role="ADMIN" if has_role(user, "ADMIN") else "PLANNER")
    return {"id": batch.id, "title": title}
