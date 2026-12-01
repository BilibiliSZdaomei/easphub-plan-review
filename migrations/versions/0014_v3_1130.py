"""Publish the November 30 rule for new European plans without repinning versions."""

from alembic import op
from sqlalchemy import select, update, delete

revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade():
    from alembic import context
    if context.is_offline_mode():
        # A SQL-only migration cannot inspect custom per-warehouse rule packages.
        # The first upgraded application process completes and acknowledges this event atomically.
        op.execute("""INSERT INTO audit (id,user_id,action,detail,created_at)
                      VALUES ('v3-1130-startup','migration-0014','待启用 1130','{}',CURRENT_TIMESTAMP)""")
        return
    from backend.standard_1130 import publish_v3_1130
    publish_v3_1130(op.get_bind())


def downgrade():
    from backend.db import Audit, Rule, Version
    conn = op.get_bind()
    rules = Rule.__table__
    conn.execute(delete(Audit.__table__).where(Audit.id=='v3-1130-startup'))
    events = conn.execute(select(Audit.id, Audit.detail).where(Audit.user_id=='migration-0014',
                          Audit.action=='启用 1130 标准')).all()
    for event_id, detail in events:
        ident = detail['rule_id']
        if conn.scalar(select(Version.id).where(Version.rule_id==ident).limit(1)):
            raise RuntimeError('已有计划引用 1130，请恢复升级前备份。')
        row = conn.execute(select(rules.c.active).where(rules.c.id==ident)).first()
        if row and not row.active:
            raise RuntimeError('1130 发布后已有新标准，请恢复升级前备份。')
        conn.execute(delete(rules).where(rules.c.id==ident))
        if detail['replaces']:
            conn.execute(update(rules).where(rules.c.id==detail['source_rule_id']).values(active=True,revision=rules.c.revision+1))
        conn.execute(delete(Audit.__table__).where(Audit.id==event_id))
