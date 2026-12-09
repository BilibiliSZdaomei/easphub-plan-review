"""Inherit Europe by default; existing plan versions keep their original rules and sheets."""
from alembic import context, op
from sqlalchemy import delete, select

revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def upgrade():
    from backend.europe_default import MARKER, PENDING, apply_pending_reset
    op.execute(f"""INSERT INTO audit (id,user_id,action,detail,created_at)
                   VALUES ('{MARKER}','migration-0017','{PENDING}','{{}}',CURRENT_TIMESTAMP)""")
    if not context.is_offline_mode():
        from backend.standard_1130 import complete_pending_1130
        conn = op.get_bind()
        complete_pending_1130(conn)
        apply_pending_reset(conn)


def downgrade():
    from backend.db import Audit, Rule
    from backend.europe_default import MARKER
    if context.is_offline_mode():
        raise RuntimeError('回退全欧默认标准需连接数据库检查规则使用情况。')
    conn = op.get_bind()
    detail = conn.scalar(select(Audit.detail).where(Audit.id == MARKER)) or {}
    disabled = conn.scalar(select(Rule.id).where(Rule.state.in_(('DISABLED', 'ARCHIVED'))).limit(1))
    if disabled or detail.get('created_default') or detail.get('rules'):
        raise RuntimeError('规则范围或禁用状态已变更，回退 0017 请恢复升级前备份。')
    conn.execute(delete(Audit.__table__).where(Audit.id == MARKER))
