"""Store the source sheets alongside the rule version used by each plan."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade():
    identity = sa.String().with_variant(
        mysql.VARCHAR(255, charset='utf8mb4', collation='utf8mb4_0900_bin'), 'mysql'
    )
    op.create_table('rule_catalogs',
        sa.Column('rule_id', identity, sa.ForeignKey('rules.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('kind', sa.String(16), primary_key=True),
        sa.Column('columns', sa.JSON(), nullable=False),
        sa.Column('rows', sa.JSON(), nullable=False))
    op.create_table('catalog_drafts',
        sa.Column('source_id', identity, sa.ForeignKey('rules.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('draft_id', identity, sa.ForeignKey('rules.id', ondelete='CASCADE'), nullable=False, unique=True))


def downgrade():
    op.drop_table('catalog_drafts')
    op.drop_table('rule_catalogs')
