"""Persistent schema and model defaults. Importing this module never opens a workspace."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import declarative_base, relationship

# MySQL needs explicit VARCHAR sizes. Other dialects keep their existing type.
# Case/accent-sensitive comparisons preserve the local SQLite identity semantics.
STRING = String().with_variant(mysql.VARCHAR(255, charset="utf8mb4", collation="utf8mb4_0900_bin"), "mysql")
REAL = Float().with_variant(mysql.DOUBLE(), "mysql")
Base = declarative_base()


def uid():
    return uuid.uuid4().hex


def now():
    return datetime.now(timezone.utc).isoformat()


class User(Base):
    __tablename__ = "users"
    id = Column(STRING, primary_key=True, default=uid)
    username = Column(STRING, unique=True, nullable=False)
    name = Column(STRING, nullable=False)
    password_hash = Column(Text, nullable=False)
    email = Column(String(254), nullable=True)
    roles = Column(JSON, nullable=False)
    warehouses = Column(JSON, nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(STRING, default=now)
    avatar = relationship("UserAvatar", uselist=False, viewonly=True)


class UserAvatar(Base):
    __tablename__ = "user_avatars"
    user_id = Column(STRING, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    preset = Column(String(16), nullable=False)
    source = Column(String(32), nullable=False)
    revision = Column(String(40), nullable=False)
    config = Column(JSON(none_as_null=True), nullable=True)


class LoginSession(Base):
    __tablename__ = "sessions"
    token_hash = Column(STRING, primary_key=True)
    user_id = Column(STRING, ForeignKey("users.id"), nullable=False)
    csrf = Column(STRING, nullable=False)
    expires = Column(REAL, nullable=False)


class ReviewVisit(Base):
    """One replaceable counter snapshot per open review. No actor, text or event stream."""
    __tablename__ = "review_visits"
    id = Column(String(64), primary_key=True)
    version_id = Column(STRING, ForeignKey("versions.id"), nullable=False, index=True)
    day = Column(Date, nullable=False, index=True)
    build = Column(Integer, nullable=False)
    sequence = Column(Integer, nullable=False)
    totals = Column(JSON, nullable=False)


class ReleaseObservation(Base):
    """One non-overlapping observation window for a released warehouse SKU."""
    __tablename__ = "release_observations"
    version_id = Column(STRING, ForeignKey("versions.id"), primary_key=True)
    row_id = Column(STRING, primary_key=True)
    warehouse = Column(STRING, nullable=False)
    sku = Column(String(64), nullable=False)
    start = Column(Date, nullable=False)
    end = Column(Date, nullable=False)
    sales = Column(Integer, nullable=False)
    stock = Column(Integer, nullable=False)
    demand = Column(Integer, nullable=False)
    filled = Column(Integer, nullable=False)
    __table_args__ = (Index("ix_observation_sku", "warehouse", "sku"),)


class UsageDay(Base):
    __tablename__ = "usage_days"
    user_id = Column(STRING, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    day = Column(Date, primary_key=True, index=True)
    views = Column(Integer, nullable=False)
    clicks = Column(Integer, nullable=False)
    friction = Column(Integer, nullable=False)


class UsageMetric(Base):
    __tablename__ = "usage_metrics"
    user_id = Column(STRING, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    day = Column(Date, primary_key=True, index=True)
    kind = Column(String(12), primary_key=True)
    page = Column(String(12), primary_key=True)
    device = Column(String(8), primary_key=True)
    target = Column(String(12), primary_key=True)
    cell = Column(Integer, primary_key=True)
    count = Column(Integer, nullable=False)


class UsageReceipt(Base):
    __tablename__ = "usage_receipts"
    id = Column(String(64), primary_key=True)
    digest = Column(String(64), nullable=False)
    nonce = Column(String(32), nullable=False)
    expires = Column(REAL, nullable=False, index=True)


class UsagePresence(Base):
    __tablename__ = "usage_presence"
    session_hash = Column(STRING, ForeignKey("sessions.token_hash", ondelete="CASCADE"), primary_key=True)
    last_seen = Column(REAL, nullable=False, index=True)


class Warehouse(Base):
    __tablename__ = "warehouses"
    code = Column(STRING, primary_key=True)
    name = Column(STRING, nullable=False)
    market = Column(STRING, nullable=False)


class V4Source(Base):
    __tablename__ = "v4_sources"
    id = Column(String(64), primary_key=True)
    payload = Column(LargeBinary().with_variant(mysql.LONGBLOB(), "mysql"), nullable=False)
    material_count = Column(Integer, nullable=False)


class DmsEdition(Base):
    __tablename__ = "dms_editions"
    revision = Column(Integer, primary_key=True, autoincrement=False)
    effective_on = Column(Date, nullable=False, index=True)
    filename = Column(STRING, nullable=False)
    digest = Column(String(64), nullable=False)
    published_at = Column(STRING, nullable=False, default=now)
    published_by = Column(STRING, nullable=False)
    summary = Column(JSON, nullable=False)


class DmsItem(Base):
    """One material across its sales organisations, valid in [revision, until)."""

    __tablename__ = "dms_items"
    material_key = Column(STRING, primary_key=True)
    revision = Column(Integer, ForeignKey("dms_editions.revision"), primary_key=True)
    until = Column(Integer)
    added = Column(Boolean, nullable=False)
    code = Column(STRING, nullable=False)
    name = Column(Text, nullable=False)
    series = Column(Text, nullable=False)
    grade = Column(String(64), nullable=False)
    hazard = Column(String(64), nullable=False)
    unit_cm3 = Column(String(64))
    organizations = Column(Integer, nullable=False)
    digest = Column(String(64), nullable=False)
    payload = Column(LargeBinary().with_variant(mysql.LONGBLOB(), "mysql"), nullable=False)
    __table_args__ = (
        Index("ix_dms_current", "until", "material_key"),
        Index("ix_dms_edition", "revision", "added"),
    )


class PartVolume(Base):
    __tablename__ = "part_volumes"
    material_key = Column(STRING, primary_key=True)
    effective_on = Column(Date, primary_key=True)
    unit_cm3 = Column(String(64), nullable=False)
    source = Column(String(20), nullable=False)


class Rule(Base):
    __tablename__ = "rules"
    id = Column(STRING, primary_key=True, default=uid)
    name = Column(STRING, nullable=False)
    scope = Column(STRING, nullable=False, default="DEFAULT")
    scope_code = Column(STRING, nullable=False, default="EUROPE")
    state = Column(STRING, default="DRAFT", nullable=False)
    active = Column(Boolean, default=False, nullable=False)
    package = Column(JSON, nullable=False)
    revision = Column(Integer, nullable=False, default=1)
    proof = Column(JSON, nullable=True)
    note = Column(Text, default="")
    creator = Column(STRING, nullable=False)
    created_at = Column(STRING, default=now)
    published_at = Column(STRING)
    publisher = Column(STRING)
    __mapper_args__ = {"version_id_col": revision}


class RuleCatalog(Base):
    __tablename__ = "rule_catalogs"
    rule_id = Column(STRING, ForeignKey("rules.id", ondelete="CASCADE"), primary_key=True)
    kind = Column(String(16), primary_key=True)
    columns = Column(JSON, nullable=False)
    rows = Column(JSON, nullable=False)


class CatalogDraft(Base):
    __tablename__ = "catalog_drafts"
    source_id = Column(STRING, ForeignKey("rules.id", ondelete="CASCADE"), primary_key=True)
    draft_id = Column(STRING, ForeignKey("rules.id", ondelete="CASCADE"), nullable=False, unique=True)


class Mapping(Base):
    __tablename__ = "mappings"
    id = Column(STRING, primary_key=True, default=uid)
    name = Column(STRING, nullable=False)
    warehouse = Column(STRING, ForeignKey("warehouses.code"), nullable=True)
    config = Column(JSON, nullable=False)
    creator = Column(STRING)
    created_at = Column(STRING, default=now)


ACTIVE_RULE_INDEX = Index(
    "uq_rules_active_scope",
    Rule.scope,
    Rule.scope_code,
    unique=True,
    sqlite_where=Rule.active.is_(True),
    postgresql_where=Rule.active.is_(True),
).ddl_if(dialect=("sqlite", "postgresql"))
from sqlalchemy import text as sql_text

MYSQL_ACTIVE_RULE_INDEX = Index(
    "uq_rules_active_scope_mysql",
    Rule.scope,
    Rule.scope_code,
    sql_text("(CASE WHEN active = 1 THEN 1 ELSE NULL END)"),
    unique=True,
).ddl_if(dialect="mysql")


class NotificationEvent(Base):
    __tablename__ = "notification_events"
    id = Column(STRING, primary_key=True, default=uid)
    payload = Column(JSON, nullable=False)
    state = Column(STRING, default="QUEUED", nullable=False, index=True)
    attempts = Column(Integer, default=0, nullable=False)
    lease = Column(REAL, default=0, nullable=False)
    created_at = Column(STRING, default=now)
    error = Column(STRING)


class WorkflowMail(Base):
    __tablename__ = "workflow_mail"
    id = Column(String(64), primary_key=True)
    event_id = Column(String(32), nullable=False)
    recipient_id = Column(STRING, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(16), nullable=False)
    warehouse = Column(STRING, nullable=False)
    batch_id = Column(STRING, nullable=False)
    version_id = Column(STRING, nullable=False)
    destination = Column(String(254), nullable=True)
    payload = Column(JSON, nullable=False)
    state = Column(String(20), nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    next_attempt_at = Column(REAL, nullable=False, default=0)
    lease_until = Column(REAL, nullable=False, default=0)
    lease_token = Column(String(64), nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(STRING, nullable=False, default=now)
    sent_at = Column(STRING, nullable=True)
    __table_args__ = (
        Index("ix_workflow_mail_due", "state", "next_attempt_at"),
        Index("ix_workflow_mail_lease", "state", "lease_until"),
        Index("ix_workflow_mail_recipient", "recipient_id", "state"),
    )


class Snapshot(Base):
    __tablename__ = "snapshots"
    id = Column(STRING, primary_key=True, default=uid)
    warehouse = Column(STRING, ForeignKey("warehouses.code"), nullable=True, index=True)
    name = Column(STRING, nullable=False)
    as_of = Column(STRING, nullable=False)
    created_at = Column(STRING, default=now)
    net_mode = Column(STRING, nullable=False)
    basis = Column(Text, nullable=False)
    items = Column(JSON, nullable=False)
    source_id = Column(STRING)
    mapping_id = Column(STRING)
    creator = Column(STRING, nullable=False)
    digest = Column(STRING, nullable=False)


class Batch(Base):
    __tablename__ = "batches"
    id = Column(STRING, primary_key=True, default=uid)
    number = Column(STRING, unique=True, nullable=False)
    title = Column(STRING, nullable=False)
    warehouse = Column(STRING, ForeignKey("warehouses.code"), nullable=False, index=True)
    period = Column(STRING, nullable=False)
    owner = Column(STRING, ForeignKey("users.id"), nullable=False)
    state = Column(STRING, nullable=False, default="DRAFT", index=True)
    current_id = Column(STRING)
    created_at = Column(STRING, default=now)
    updated_at = Column(STRING, default=now)


class Version(Base):
    __tablename__ = "versions"
    id = Column(STRING, primary_key=True, default=uid)
    batch_id = Column(STRING, ForeignKey("batches.id"), nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    revision = Column(Integer, nullable=False, default=1)
    state = Column(STRING, nullable=False, default="DRAFT")
    snapshot_id = Column(STRING, ForeignKey("snapshots.id"), nullable=True)
    reviewer_id = Column(STRING, nullable=True)
    reviewer_name = Column(STRING, nullable=True)
    rule_id = Column(STRING, ForeignKey("rules.id"), nullable=False)
    items = Column(JSON, nullable=False)
    row_counts = Column(JSON(none_as_null=True))
    created_at = Column(STRING, default=now)
    submitted_at = Column(STRING)
    finalized_at = Column(STRING)
    __table_args__ = (
        UniqueConstraint("batch_id", "seq"),
        # Include all header fields so queue reads never have to fetch the large JSON body.
        Index(
            "ix_versions_header",
            batch_id, id, seq, revision, state, snapshot_id, rule_id, reviewer_id, reviewer_name,
            created_at, submitted_at, finalized_at, row_counts,
        ).ddl_if(dialect="sqlite"),
    )
    __mapper_args__ = {"version_id_col": revision}


class OrderRound(Base):
    """Execution is tracked independently of the frozen review version."""
    __tablename__ = "order_rounds"
    version_id = Column(STRING, ForeignKey("versions.id"), primary_key=True)
    revision = Column(Integer, nullable=False)
    verified = Column(Boolean, nullable=False)
    counts = Column(JSON, nullable=False)


class OrderEntry(Base):
    __tablename__ = "order_entries"
    id = Column(STRING, primary_key=True, default=uid)
    version_id = Column(STRING, ForeignKey("versions.id"), nullable=False)
    seq = Column(Integer, nullable=False)
    kind = Column(String(16), nullable=False)
    actor_id = Column(STRING, nullable=False)
    actor_name = Column(STRING, nullable=False)
    created_at = Column(STRING, nullable=False, default=now)
    order_date = Column(Date)
    reference = Column(STRING)
    note = Column(STRING)
    reverses = Column(STRING, unique=True)
    lines = Column(JSON, nullable=False)
    __table_args__ = (UniqueConstraint("version_id", "seq"),)


class PlanHistoryEntry(Base):
    __abstract__ = True
    version_id = Column(STRING, ForeignKey("versions.id"), primary_key=True)
    revision = Column(Integer, primary_key=True)
    actor_id = Column(STRING, nullable=False)
    label = Column(STRING, nullable=False)
    row_count = Column(Integer, nullable=False)
    payload = Column(LargeBinary().with_variant(mysql.LONGBLOB(), "mysql"), nullable=False)


class PlanUndo(PlanHistoryEntry):
    __tablename__ = "plan_undo"


class PlanRedo(PlanHistoryEntry):
    __tablename__ = "plan_redo"


class Audit(Base):
    __tablename__ = "audit"
    id = Column(STRING, primary_key=True, default=uid)
    user_id = Column(STRING, nullable=False)
    action = Column(STRING, nullable=False)
    warehouse = Column(STRING, index=True)
    batch_id = Column(STRING, index=True)
    version_id = Column(STRING)
    detail = Column(JSON, nullable=False)
    created_at = Column(STRING, default=now)


class MaterialEvent(Base):
    """One affected line of a committed business audit event."""

    __tablename__ = "material_events"
    audit_id = Column(STRING, ForeignKey("audit.id"), primary_key=True)
    row_id = Column(STRING, primary_key=True)
    batch_id = Column(STRING, nullable=False)
    version_id = Column(STRING, nullable=False)
    material_key = Column(String(64), nullable=False)
    code = Column(Text, nullable=False)
    name = Column(Text, nullable=False)
    operation = Column(String(12), nullable=False)
    before = Column(JSON, nullable=False)
    after = Column(JSON, nullable=False)
    snapshot = Column(LargeBinary().with_variant(mysql.LONGBLOB(), "mysql"))
    __table_args__ = (Index("ix_material_event_lookup", "batch_id", "material_key"),)


class Notification(Base):
    __tablename__ = "notifications"
    id = Column(STRING, primary_key=True, default=uid)
    user_id = Column(STRING, ForeignKey("users.id"), nullable=False, index=True)
    batch_id = Column(STRING, nullable=False)
    warehouse = Column(STRING, nullable=False)
    kind = Column(STRING)
    version_id = Column(STRING)
    occurred_at = Column(STRING)
    __table_args__ = (
        Index("ix_notice_inbox", "user_id", "created_at"),
        Index("ix_notice_version", "user_id", "version_id"),
    )
    text = Column(Text, nullable=False)
    seen = Column(Boolean, default=False, nullable=False)
    created_at = Column(STRING, default=now)


class Job(Base):
    __tablename__ = "jobs"
    id = Column(STRING, primary_key=True, default=uid)
    kind = Column(STRING, nullable=False)
    user_id = Column(STRING, nullable=False)
    warehouse = Column(STRING, nullable=False, index=True)
    state = Column(STRING, default="QUEUED", nullable=False, index=True)
    payload = Column(JSON, nullable=False)
    result = Column(JSON)
    error = Column(Text)
    lease = Column(REAL, default=0, nullable=False)
    attempts = Column(Integer, default=0, nullable=False)
    created_at = Column(STRING, default=now)
    finished_at = Column(STRING)
    committed_id = Column(STRING)


class Idempotency(Base):
    __tablename__ = "idempotency"
    key = Column(STRING, primary_key=True)
    digest = Column(STRING, nullable=False)
    response = Column(JSON, nullable=False)
    created_at = Column(STRING, default=now)
