"""Keep rounded zero for new V4 plans, retaining V4-1211 for existing work."""
from alembic import context, op
import sqlalchemy as sa

revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def upgrade():
    from backend.standard_1212 import ACTOR, MARKER, PENDING, apply_pending_zero
    op.execute(f"INSERT INTO audit (id,user_id,action,detail,created_at) VALUES ('{MARKER}','{ACTOR}','{PENDING}','{{}}',CURRENT_TIMESTAMP)")
    if not context.is_offline_mode():
        apply_pending_zero(op.get_bind())


def downgrade():
    from backend.db import Audit, Rule, Version, RuleCatalog, CatalogDraft
    from backend.standard_1212 import ACTOR, MARKER
    from backend.v4 import ZERO_REVISION as REVISION
    if context.is_offline_mode():
        raise RuntimeError('回退前需连接数据库核对标准使用情况。')
    conn = op.get_bind()
    detail = conn.scalar(sa.select(Audit.detail).where(Audit.id == MARKER)) or {}
    changed = detail.get('rule_versions', {})
    generated = set(changed.values())
    rules = Rule.__table__
    current = {r.id:r for r in conn.execute(sa.select(rules)).mappings()
               if r.package.get('v4_revision') == REVISION}
    if (set(current) != generated
            or any(not r.active or r.revision != 1 or r.creator != ACTOR for r in current.values())
            or conn.scalar(sa.select(Version.id).where(Version.rule_id.in_(generated)).limit(1))
            or conn.scalar(sa.select(CatalogDraft.source_id).where(CatalogDraft.source_id.in_(generated)).limit(1))):
        raise RuntimeError('新标准已使用，回退请恢复升级前备份。')
    if generated:
        conn.execute(sa.delete(RuleCatalog.__table__).where(RuleCatalog.rule_id.in_(generated)))
        conn.execute(sa.delete(rules).where(rules.c.id.in_(generated)))
        conn.execute(sa.update(rules).where(rules.c.id.in_(changed)).values(active=True,revision=rules.c.revision-1))
    conn.execute(sa.delete(Audit.__table__).where(Audit.id==MARKER))
