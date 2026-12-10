"""Keep the plan list independent of the size of its material sheets."""
from alembic import context, op
import sqlalchemy as sa

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def upgrade():
    offline=context.is_offline_mode()
    # MySQL can commit the ALTER before a later interruption in the backfill.
    if offline or 'row_counts' not in {column['name'] for column in sa.inspect(op.get_bind()).get_columns('versions')}:
        op.add_column('versions', sa.Column('row_counts', sa.JSON(none_as_null=True)))
    if not offline:
        from backend.db import backfill_row_counts
        backfill_row_counts(op.get_bind())


def downgrade():
    op.drop_column('versions', 'row_counts')
