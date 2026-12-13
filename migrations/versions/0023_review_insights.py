"""Review visit counters and measured outcomes for released lines."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade():
    key = sa.String().with_variant(
        mysql.VARCHAR(255, charset="utf8mb4", collation="utf8mb4_0900_bin"), "mysql"
    )
    op.create_table(
        "review_visits",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("version_id", key, sa.ForeignKey("versions.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("build", sa.Integer(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("totals", sa.JSON(), nullable=False),
    )
    op.create_index("ix_review_visits_version_id", "review_visits", ["version_id"])
    op.create_index("ix_review_visits_day", "review_visits", ["day"])
    op.create_table(
        "release_observations",
        sa.Column("version_id", key, sa.ForeignKey("versions.id"), primary_key=True),
        sa.Column("row_id", key, primary_key=True),
        sa.Column("warehouse", key, nullable=False),
        sa.Column("sku", sa.String(64), nullable=False),
        sa.Column("start", sa.Date(), nullable=False),
        sa.Column("end", sa.Date(), nullable=False),
        *[sa.Column(name, sa.Integer(), nullable=False) for name in ("sales", "stock", "demand", "filled")],
    )
    op.create_index("ix_observation_sku", "release_observations", ["warehouse", "sku"])


def downgrade():
    op.drop_table("release_observations")
    op.drop_table("review_visits")
