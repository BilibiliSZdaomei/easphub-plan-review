"""Introduce versioned price and volume lookups and activate the 1211 standard."""
from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None


def upgrade():
    from backend.standard_1211 import MARKER, PENDING, apply_pending_v4
    op.create_table('v4_sources',sa.Column('id',sa.String(64),primary_key=True),
                    sa.Column('payload',sa.LargeBinary().with_variant(mysql.LONGBLOB(),'mysql'),nullable=False),
                    sa.Column('material_count',sa.Integer(),nullable=False))
    op.execute(f"INSERT INTO audit (id,user_id,action,detail,created_at) VALUES ('{MARKER}','migration-0021','{PENDING}','{{}}',CURRENT_TIMESTAMP)")
    if not context.is_offline_mode():
        apply_pending_v4(op.get_bind())


def downgrade():
    from backend.db import Audit, Rule, V4Source, Version, RuleCatalog, CatalogDraft
    from backend.standard_1211 import MARKER
    if context.is_offline_mode():
        raise RuntimeError('回退 0021 需要连接数据库核对现有规则。')
    conn=op.get_bind()
    detail=conn.scalar(sa.select(Audit.detail).where(Audit.id==MARKER)) or {}
    changed=detail.get('rule_versions',{})
    generated=set(changed.values())
    if detail.get('created_default'): generated.add(detail['created_default'])
    rules=Rule.__table__
    current={r.id:r for r in conn.execute(sa.select(rules)).mappings() if r.package.get('model')=='V4'}
    if (set(current)!=generated or any(not r.active or r.revision!=1 or r.creator!='migration-0021' for r in current.values())
            or conn.scalar(sa.select(Version.id).where(Version.rule_id.in_(generated)).limit(1))
            or conn.scalar(sa.select(CatalogDraft.source_id).where(CatalogDraft.source_id.in_(generated)).limit(1))
            or conn.scalar(sa.select(V4Source.id).limit(1))):
        raise RuntimeError('V4 已使用，回退请恢复升级前备份。')
    if generated:
        conn.execute(sa.delete(RuleCatalog.__table__).where(RuleCatalog.rule_id.in_(generated)))
        conn.execute(sa.delete(rules).where(rules.c.id.in_(generated)))
        conn.execute(sa.update(rules).where(rules.c.id.in_(changed)).values(active=True,revision=rules.c.revision+1))
    conn.execute(sa.delete(Audit.__table__).where(Audit.id==MARKER))
    op.drop_table('v4_sources')
