"""Dated unit volumes from the European material master."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None


def upgrade():
    key = sa.String().with_variant(mysql.VARCHAR(255, charset='utf8mb4', collation='utf8mb4_0900_bin'), 'mysql')
    op.create_table('part_volumes',
                    sa.Column('material_key', key, primary_key=True),
                    sa.Column('effective_on', sa.Date(), primary_key=True),
                    sa.Column('unit_cm3', sa.String(64), nullable=False),
                    sa.Column('source', sa.String(20), nullable=False))


def downgrade():
    op.drop_table('part_volumes')
