"""Versioned European DMS material library. No change to saved rules or plans."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade():
    key = sa.String().with_variant(mysql.VARCHAR(255, charset="utf8mb4", collation="utf8mb4_0900_bin"), "mysql")
    op.create_table(
        "dms_editions",
        sa.Column("revision", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("effective_on", sa.Date(), nullable=False, index=True),
        sa.Column("filename", key, nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("published_at", key, nullable=False),
        sa.Column("published_by", key, nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
    )
    op.create_table(
        "dms_items",
        sa.Column("material_key", key, primary_key=True),
        sa.Column("revision", sa.Integer(), sa.ForeignKey("dms_editions.revision"), primary_key=True),
        sa.Column("until", sa.Integer()),
        sa.Column("added", sa.Boolean(), nullable=False),
        sa.Column("code", key, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("series", sa.Text(), nullable=False),
        sa.Column("grade", sa.String(64), nullable=False),
        sa.Column("hazard", sa.String(64), nullable=False),
        sa.Column("unit_cm3", sa.String(64)),
        sa.Column("organizations", sa.Integer(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("payload", sa.LargeBinary().with_variant(mysql.LONGBLOB(), "mysql"), nullable=False),
    )
    op.create_index("ix_dms_current", "dms_items", ["until", "material_key"])
    op.create_index("ix_dms_edition", "dms_items", ["revision", "added"])


def downgrade():
    op.drop_table("dms_items")
    op.drop_table("dms_editions")
