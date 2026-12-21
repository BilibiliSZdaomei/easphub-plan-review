"""Database sessions, audit persistence and Alembic startup. Models are re-exported for older migrations."""

import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import ACTIVE_RULE_INDEX as ACTIVE_RULE_INDEX
from .models import MYSQL_ACTIVE_RULE_INDEX as MYSQL_ACTIVE_RULE_INDEX
from .models import REAL as REAL
from .models import STRING as STRING
from .models import Audit as Audit
from .models import Base as Base
from .models import Batch as Batch
from .models import CatalogDraft as CatalogDraft
from .models import Idempotency as Idempotency
from .models import Job as Job
from .models import LoginSession as LoginSession
from .models import Mapping as Mapping
from .models import MaterialEvent as MaterialEvent
from .models import Notification as Notification
from .models import NotificationEvent as NotificationEvent
from .models import PartVolume as PartVolume
from .models import PlanHistoryEntry as PlanHistoryEntry
from .models import PlanRedo as PlanRedo
from .models import PlanUndo as PlanUndo
from .models import Rule as Rule
from .models import RuleCatalog as RuleCatalog
from .models import Snapshot as Snapshot
from .models import UsageDay as UsageDay
from .models import UsageMetric as UsageMetric
from .models import UsagePresence as UsagePresence
from .models import UsageReceipt as UsageReceipt
from .models import User as User
from .models import UserAvatar as UserAvatar
from .models import V4Source as V4Source
from .models import Version as Version
from .models import Warehouse as Warehouse
from .models import WorkflowMail as WorkflowMail
from .models import now as now
from .models import uid as uid

REQUEST_ID = ContextVar("request_id", default="background")
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from .settings import data_directory, database_url

SCHEMA_REVISION = "0027"

ROOT = Path(__file__).resolve().parents[1]
DATA = data_directory()
DATA.mkdir(parents=True, exist_ok=True)
URL = database_url(DATA)
engine = create_engine(
    URL,
    connect_args={"check_same_thread": False, "timeout": 30}
    if URL.startswith("sqlite")
    else {"connect_timeout": 5},
    pool_pre_ping=True,
    hide_parameters=True,
)
if URL.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def configure_sqlite(conn, record):
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        # A single large review can exceed SQLite's default 1000-page checkpoint.
        # Amortize copying WAL pages back to the database without changing the
        # synchronous setting or the commit boundary of any individual decision.
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        checkpoint_pages = 32 * 1024 * 1024 // page_size
        conn.execute(f"PRAGMA wal_autocheckpoint={checkpoint_pages}")
        conn.execute("PRAGMA busy_timeout=30000")
        # Local SQLite may have to walk a large items value just to read the
        # timestamps after it. Map up to 128 MiB of clean pages across readers.
        conn.execute("PRAGMA mmap_size=134217728")
        # Freshly committed WAL pages are not memory mapped.
        conn.execute("PRAGMA cache_size=-32768")


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


@event.listens_for(Version, "before_insert")
@event.listens_for(Version, "before_update")
def store_row_counts(mapper, connection, version):
    from sqlalchemy import inspect

    if inspect(version).attrs["items"].history.has_changes():
        from sqlalchemy.orm.attributes import flag_modified

        from .plans.counts import summary

        version.row_counts = summary(version.items)
        # A legacy returned draft can already have these counts projected in memory.
        flag_modified(version, "row_counts")


def backfill_row_counts(connection):
    """Upgrade previous installations one version at a time, including offline migrations."""
    from .plans.counts import summary

    table = Version.__table__
    missing = table.c.row_counts.is_(None)
    while ids := connection.scalars(select(table.c.id).where(missing).limit(64)).all():
        for version_id in ids:
            items = connection.scalar(select(table.c["items"]).where(table.c.id == version_id))
            connection.execute(
                table.update().where(table.c.id == version_id, missing).values(row_counts=summary(items))
            )


def _plan_audit_time(db, batch_id):
    # UUIDs cannot order two actions recorded on the same clock tick. Serialize the
    # timestamp with the plan so another worker observes the same handoff boundary.
    conn = db.connection()
    latest = (
        select(Audit.created_at).where(Audit.batch_id == batch_id).order_by(Audit.created_at.desc()).limit(1)
    )
    if conn.dialect.name == "sqlite":
        if not conn.connection.driver_connection.in_transaction:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
    else:
        conn.execute(select(Batch.id).where(Batch.id == batch_id).with_for_update()).first()
        latest = latest.with_for_update()
    last = conn.scalar(latest) or ""
    for entry in db.new:
        if isinstance(entry, Audit) and entry.batch_id == batch_id and entry.created_at:
            last = max(last, entry.created_at)
    stamp = datetime.now(timezone.utc)
    if last:
        previous = datetime.fromisoformat(last)
        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=timezone.utc)
        stamp = max(stamp, previous + timedelta(microseconds=1))
    return stamp.isoformat(timespec="microseconds")


def audit(
    db,
    user,
    action,
    warehouse=None,
    batch=None,
    version=None,
    *,
    material_rows=None,
    material_before=None,
    material_after=None,
    include_unchanged=False,
    **detail,
):
    detail["request_id"] = REQUEST_ID.get()
    capture = material_rows is not None or material_before is not None or material_after is not None
    if batch or capture:
        from .audit_identity import actor_name, role_at_write

        detail["actor_name"] = actor_name(action, detail, user.name)
        role = role_at_write(action, detail, user.roles)
        if role:
            detail["actor_role"] = role
    if capture:
        detail["material_trace"] = 1
    entry = Audit(
        id=uid(),
        user_id=user.id,
        action=action,
        warehouse=warehouse,
        batch_id=batch,
        version_id=version,
        detail=detail,
        created_at=_plan_audit_time(db, batch) if batch else now(),
    )
    db.add(entry)
    if capture:
        from .material_capture import record_lines

        record_lines(db, entry, material_rows, material_before, material_after, include_unchanged)
    logging.getLogger("uvicorn.error").info(
        "audit request=%s batch=%s version=%s action=%s",
        REQUEST_ID.get(),
        batch or "-",
        version or "-",
        action,
    )


def begin_report_snapshot(db, *, will_write=False):
    # The SQLite driver in legacy mode does not start a transaction for SELECT.
    # Pin the rows and history to the same snapshot while a reviewer can still edit.
    connection = db.connection()
    if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN IMMEDIATE" if will_write else "BEGIN")


def init_db():
    if os.environ.get("PLAN_REVIEW_DEMO", "0") == "1":
        Base.metadata.create_all(engine)
    else:
        from sqlalchemy import inspect, text

        if "alembic_version" not in inspect(engine).get_table_names():
            raise RuntimeError("正式环境请先运行 python -m alembic upgrade head")
        with engine.connect() as db:
            if db.execute(text("SELECT version_num FROM alembic_version")).scalar() != SCHEMA_REVISION:
                raise RuntimeError("数据库版本与应用不一致，请先完成迁移")
        # Offline SQL migrations defer the per-installation rule conversion until startup.
        with engine.begin() as conn:
            from .europe_default import apply_pending_reset
            from .standard_1130 import complete_pending_1130

            complete_pending_1130(conn)
            apply_pending_reset(conn)
            from .standard_1211 import apply_pending_v4

            apply_pending_v4(conn)
            from .standard_1212 import apply_pending_zero

            apply_pending_zero(conn)
            from .standard_1217 import apply_pending_indicators

            apply_pending_indicators(conn)
            backfill_row_counts(conn)


@contextmanager
def transaction():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
