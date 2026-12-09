"""Use a null warehouse for explicitly Europe-wide snapshots and mappings."""
from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision='0016'
down_revision='0015'
branch_labels=None
depends_on=None


def change(nullable):
    conn=op.get_bind()
    sqlite=conn.dialect.name=='sqlite'
    if sqlite:
        # Versions may already reference a snapshot. Keep those keys while Alembic
        # rebuilds the parent table, then check every reference before committing.
        if not conn.connection.driver_connection.in_transaction:
            conn.exec_driver_sql('BEGIN')
        conn.exec_driver_sql('PRAGMA defer_foreign_keys=ON')
    key=sa.String().with_variant(mysql.VARCHAR(255,charset='utf8mb4',collation='utf8mb4_0900_bin'),'mysql')
    for name in ('snapshots','mappings'):
        with op.batch_alter_table(name) as batch:
            batch.alter_column('warehouse',existing_type=key,nullable=nullable)
    if sqlite:
        if conn.exec_driver_sql('PRAGMA foreign_key_check').first():
            raise RuntimeError('共享范围迁移后存在无效的外键引用')
        conn.exec_driver_sql('PRAGMA defer_foreign_keys=OFF')


def upgrade():
    change(True)


def downgrade():
    if not context.is_offline_mode():
        for name in ('snapshots','mappings'):
            if op.get_bind().execute(sa.text(f'SELECT 1 FROM {name} WHERE warehouse IS NULL LIMIT 1')).first():
                raise RuntimeError('全欧数据仍在使用，无法降级为单仓范围')
    change(False)

