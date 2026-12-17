"""Add order execution without inferring purchasing actions from past approvals."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade():
    key = sa.String().with_variant(mysql.VARCHAR(255, charset="utf8mb4", collation="utf8mb4_0900_bin"), "mysql")
    op.create_table(
        "order_rounds",
        sa.Column("version_id", key, sa.ForeignKey("versions.id"), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("counts", sa.JSON(), nullable=False),
    )
    op.create_table(
        "order_entries",
        sa.Column("id", key, primary_key=True),
        sa.Column("version_id", key, sa.ForeignKey("versions.id"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("actor_id", key, nullable=False),
        sa.Column("actor_name", key, nullable=False),
        sa.Column("created_at", key, nullable=False),
        sa.Column("order_date", sa.Date()),
        sa.Column("reference", key),
        sa.Column("note", key),
        sa.Column("reverses", key, unique=True),
        sa.Column("lines", sa.JSON(), nullable=False),
        sa.UniqueConstraint("version_id", "seq"),
    )


def downgrade():
    op.drop_table("order_entries")
    op.drop_table("order_rounds")
