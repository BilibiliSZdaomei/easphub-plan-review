"""Keep SQLite queue reads off the large line-item overflow pages."""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_context().dialect.name == "sqlite":
        op.create_index(
            "ix_versions_header",
            "versions",
            [
                "batch_id",
                "id",
                "seq",
                "revision",
                "state",
                "snapshot_id",
                "rule_id",
                "reviewer_id",
                "reviewer_name",
                "created_at",
                "submitted_at",
                "finalized_at",
                "row_counts",
            ],
        )


def downgrade():
    if op.get_context().dialect.name == "sqlite":
        op.drop_index("ix_versions_header", table_name="versions")
