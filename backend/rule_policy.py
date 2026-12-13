"""Shared rule access, integrity checks and publication constraints."""

from sqlalchemy import select

from .api_common import once
from .auth import role, scope
from .db import (
    Audit,
    CatalogDraft,
    Job,
    Rule,
    RuleCatalog,
    Version,
    Warehouse,
    audit,
)
from .exceptions import demand
from .markets import EUROPE, applies_to, rule_scopes
from .rules import (
    is_v3_1130,
)


def check_master_scope(package, kind, code):
    master = package.get("master_data")
    demand(
        master is None or (kind == "WAREHOUSE" and master["warehouse"] == code),
        "物料主数据只能用于所属仓库的标准",
    )


def rule_access(db, user, rule_id, *, lock=False):
    r = db.get(Rule, rule_id, with_for_update=lock, populate_existing=lock)
    demand(r is not None, "规则不存在", 404)
    if r.scope == "WAREHOUSE":
        scope(user, r.scope_code)
    elif r.scope == "MARKET":
        demand(
            bool(
                db.scalar(
                    select(Warehouse).where(
                        Warehouse.code.in_(user.warehouses), Warehouse.market == r.scope_code
                    )
                )
            ),
            "没有该市场规则权限",
            403,
        )
    elif r.scope == "DEFAULT" and r.scope_code == EUROPE:
        allowed = db.scalars(select(Warehouse).where(Warehouse.code.in_(user.warehouses)))
        demand(any(applies_to("DEFAULT", EUROPE, w) for w in allowed), "没有欧洲市场的规则权限", 403)
    return r


def editable_scope(db, user, kind, code):
    affected = {w.code for w in db.scalars(select(Warehouse)) if applies_to(kind, code, w)}
    demand(affected and affected <= set(user.warehouses), "只能维护已获全部仓库授权的标准", 403)


def rule_json(r, proof_visible=True):
    proof = r.proof if proof_visible else None
    if proof:
        proof = {**proof, "changes": proof.get("changes", [])[:100]}
    return {
        "id": r.id,
        "name": r.name,
        "scope": r.scope,
        "scope_code": r.scope_code,
        "state": r.state,
        "active": r.active,
        "package": r.package,
        "revision": r.revision,
        "note": r.note,
        "proof": proof,
        "created_at": r.created_at,
        "published_at": r.published_at,
    }


def rule_references(db, rule_id=None):
    def collect(column, *where):
        query = select(column).where(*where)
        if rule_id is None:
            query = query.distinct()
        else:
            # Use current reads after locking the rule, also under MySQL REPEATABLE READ.
            query = query.where(column == rule_id).with_for_update()
        return {value for value in db.scalars(query) if value}

    plans = collect(Version.rule_id)
    # A basis change can move a plan off a rule while undo, redo and the plan's audit
    # history still refer to it. Read the compact audit fields, not compressed plan rows.
    for key in ("old_rule", "new_rule"):
        plans.update(collect(Audit.detail[key].as_string(), Audit.action == "切换计算依据"))
    dependencies = collect(CatalogDraft.source_id)
    dependencies.update(collect(Rule.proof["baseline_rule_id"].as_string(), Rule.state == "DRAFT"))
    dependencies.update(
        collect(
            Job.payload["validation_rule_id"].as_string(),
            Job.kind == "import",
            Job.state.in_(("QUEUED", "RUNNING")),
        )
    )
    return plans, dependencies


DELETE_REASONS = {
    "ACTIVE": "这是现行标准，请先禁用或发布替代标准",
    "REFERENCED": "计划记录已使用此标准，需保留审核依据",
    "DEPENDENCY": "其他草稿或导入任务正在使用此标准",
    "CATALOG_DRAFT": "请在分类清单中丢弃此维护草稿",
}


def deletion_block(rule, can_edit, catalog_draft, references):
    plans, dependencies = references
    if not can_edit:
        return "PERMISSION"
    if rule.active:
        return "ACTIVE"
    if rule.id in plans:
        return "REFERENCED"
    if catalog_draft:
        return "CATALOG_DRAFT"
    if rule.id in dependencies:
        return "DEPENDENCY"
    return None


DISABLE_REASONS = {
    "NOT_ACTIVE": "仅可禁用当前生效的标准",
    "LAST_DEFAULT": "请先发布替代的全欧默认标准",
    "NO_FALLBACK": "禁用后有仓库缺少可用标准，请先发布上级标准",
}


def disable_block(kind, code, is_active, can_edit, affected, active_scopes):
    if not can_edit:
        return "PERMISSION"
    if not is_active:
        return "NOT_ACTIVE"
    remaining = active_scopes - {(kind, code)}
    if kind == "DEFAULT" and (code == EUROPE or ("DEFAULT", EUROPE) not in remaining):
        return "LAST_DEFAULT"
    if any(not remaining.intersection(rule_scopes(w)) for w in affected):
        return "NO_FALLBACK"
    return None


def delete_rule_version(rule_id, data, request, ctx, *, catalog=False):
    db, user = ctx
    role(user, "REVIEWER")

    def remove():
        rule = rule_access(db, user, rule_id, lock=True)
        editable_scope(db, user, rule.scope, rule.scope_code)
        demand(
            type(data.get("revision")) is int and data["revision"] == rule.revision,
            "版本已更新，请刷新后重试",
            409,
        )
        link = db.scalar(select(CatalogDraft).where(CatalogDraft.draft_id == rule.id).with_for_update())
        if catalog:
            demand(rule.state == "DRAFT" and link is not None, "请选择尚未发布的清单草稿", 409)
        blocked = deletion_block(rule, True, link is not None and not catalog, rule_references(db, rule_id))
        demand(not blocked, DELETE_REASONS.get(blocked), 409)
        result = {"deleted_id": rule.id, "scope": rule.scope, "scope_code": rule.scope_code}
        if link:
            result["source_id"] = link.source_id
        # Both the three sheets and the source-to-draft link belong to the deleted version.
        # Their CASCADEs leave the source rule and its independently stored sheets intact.
        audit(
            db,
            user,
            "丢弃分类清单草稿" if catalog else "删除审核标准",
            rule_id=rule.id,
            name=rule.name,
            revision=rule.revision,
            state=rule.state,
            scope=rule.scope,
            scope_code=rule.scope_code,
            source_id=link.source_id if link else None,
        )
        db.delete(rule)
        db.flush()
        return result

    result = once(db, user, request, data, remove, replay_conflicts=True)
    editable_scope(db, user, result["scope"], result["scope_code"])
    return result


def ordinary_rule(db, r):
    demand(
        not db.scalar(select(CatalogDraft.draft_id).where(CatalogDraft.draft_id == r.id)),
        "请在分类清单中维护此草稿",
        409,
    )


def check_current_catalogs(db, draft, baseline):
    if not baseline or not is_v3_1130(draft.package):
        return

    def contents(rule_id):
        return {
            s.kind: (s.columns, s.rows)
            for s in db.scalars(select(RuleCatalog).where(RuleCatalog.rule_id == rule_id))
        }

    published = contents(baseline.id)
    if published:
        demand(contents(draft.id) == published, "此草稿的分类清单与现行版本不同，请从现行标准新建草稿", 409)
