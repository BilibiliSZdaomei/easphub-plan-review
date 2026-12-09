"""Persist item-level audit evidence without inferring past values."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None


def upgrade():
    string = sa.String().with_variant(mysql.VARCHAR(255, charset='utf8mb4', collation='utf8mb4_0900_bin'), 'mysql')
    op.create_table('material_events',
                    sa.Column('audit_id', string, sa.ForeignKey('audit.id'), primary_key=True),
                    sa.Column('row_id', string, primary_key=True),
                    sa.Column('batch_id', string, nullable=False),
                    sa.Column('version_id', string, nullable=False),
                    sa.Column('material_key', sa.String(64), nullable=False),
                    sa.Column('code', sa.Text, nullable=False),
                    sa.Column('name', sa.Text, nullable=False),
                    sa.Column('operation', sa.String(12), nullable=False),
                    sa.Column('before', sa.JSON, nullable=False),
                    sa.Column('after', sa.JSON, nullable=False),
                    sa.Column('snapshot', sa.LargeBinary().with_variant(mysql.LONGBLOB(), 'mysql')))
    op.create_index('ix_material_event_lookup', 'material_events', ['batch_id', 'material_key'])


def downgrade():
    op.drop_table('material_events')
