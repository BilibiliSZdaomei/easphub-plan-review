from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import uuid
from contextvars import ContextVar
import logging
REQUEST_ID=ContextVar('request_id',default='background')
from sqlalchemy import create_engine, event, Column, String, Integer, Boolean, Date, Text, JSON, Float, ForeignKey, UniqueConstraint,Index
from sqlalchemy.orm import declarative_base, relationship, sessionmaker
from sqlalchemy import LargeBinary, select
from sqlalchemy.dialects import mysql
# MySQL needs explicit VARCHAR sizes. Other dialects keep their existing type.
# Case/accent-sensitive comparisons preserve the local SQLite identity semantics.
STRING = String().with_variant(mysql.VARCHAR(255, charset='utf8mb4', collation='utf8mb4_0900_bin'), 'mysql')
REAL = Float().with_variant(mysql.DOUBLE(), 'mysql')
from .settings import data_directory, database_url
SCHEMA_REVISION = '0021'

ROOT=Path(__file__).resolve().parents[1]
DATA=data_directory()
DATA.mkdir(parents=True,exist_ok=True)
URL=database_url(DATA)
engine=create_engine(URL,connect_args={'check_same_thread':False,'timeout':30} if URL.startswith('sqlite') else {'connect_timeout':5},pool_pre_ping=True,hide_parameters=True)
if URL.startswith('sqlite'):
    @event.listens_for(engine,'connect')
    def configure_sqlite(conn,record):
        conn.execute('PRAGMA foreign_keys=ON'); conn.execute('PRAGMA journal_mode=WAL'); conn.execute('PRAGMA busy_timeout=30000')
SessionLocal=sessionmaker(bind=engine,expire_on_commit=False)
Base=declarative_base()
def uid(): return uuid.uuid4().hex
def now(): return datetime.now(timezone.utc).isoformat()

class User(Base):
    __tablename__='users'
    id=Column(STRING,primary_key=True,default=uid); username=Column(STRING,unique=True,nullable=False)
    name=Column(STRING,nullable=False); password_hash=Column(Text,nullable=False)
    email=Column(String(254),nullable=True)
    roles=Column(JSON,nullable=False); warehouses=Column(JSON,nullable=False)
    active=Column(Boolean,default=True,nullable=False); created_at=Column(STRING,default=now)
    avatar=relationship('UserAvatar',uselist=False,viewonly=True)

class UserAvatar(Base):
    __tablename__='user_avatars'
    user_id=Column(STRING,ForeignKey('users.id',ondelete='CASCADE'),primary_key=True)
    preset=Column(String(16),nullable=False)
    source=Column(String(32),nullable=False)
    revision=Column(String(40),nullable=False)
    config=Column(JSON(none_as_null=True),nullable=True)

class LoginSession(Base):
    __tablename__='sessions'
    token_hash=Column(STRING,primary_key=True); user_id=Column(STRING,ForeignKey('users.id'),nullable=False)
    csrf=Column(STRING,nullable=False); expires=Column(REAL,nullable=False)


class UsageDay(Base):
    __tablename__='usage_days'
    user_id=Column(STRING,ForeignKey('users.id',ondelete='CASCADE'),primary_key=True)
    day=Column(Date,primary_key=True,index=True)
    views=Column(Integer,nullable=False); clicks=Column(Integer,nullable=False); friction=Column(Integer,nullable=False)


class UsageMetric(Base):
    __tablename__='usage_metrics'
    user_id=Column(STRING,ForeignKey('users.id',ondelete='CASCADE'),primary_key=True)
    day=Column(Date,primary_key=True,index=True)
    kind=Column(String(12),primary_key=True); page=Column(String(12),primary_key=True)
    device=Column(String(8),primary_key=True); target=Column(String(12),primary_key=True)
    cell=Column(Integer,primary_key=True); count=Column(Integer,nullable=False)


class UsageReceipt(Base):
    __tablename__='usage_receipts'
    id=Column(String(64),primary_key=True); digest=Column(String(64),nullable=False)
    nonce=Column(String(32),nullable=False); expires=Column(REAL,nullable=False,index=True)


class UsagePresence(Base):
    __tablename__='usage_presence'
    session_hash=Column(STRING,ForeignKey('sessions.token_hash',ondelete='CASCADE'),primary_key=True)
    last_seen=Column(REAL,nullable=False,index=True)

class Warehouse(Base):
    __tablename__='warehouses'
    code=Column(STRING,primary_key=True); name=Column(STRING,nullable=False); market=Column(STRING,nullable=False)

class V4Source(Base):
    __tablename__ = 'v4_sources'
    id = Column(String(64), primary_key=True)
    payload = Column(LargeBinary().with_variant(mysql.LONGBLOB(), 'mysql'), nullable=False)
    material_count = Column(Integer, nullable=False)


class PartVolume(Base):
    __tablename__ = 'part_volumes'
    material_key = Column(STRING, primary_key=True)
    effective_on = Column(Date, primary_key=True)
    unit_cm3 = Column(String(64), nullable=False)
    source = Column(String(20), nullable=False)

class Rule(Base):
    __tablename__='rules'
    id=Column(STRING,primary_key=True,default=uid); name=Column(STRING,nullable=False)
    scope=Column(STRING,nullable=False,default='DEFAULT'); scope_code=Column(STRING,nullable=False,default='EUROPE')
    state=Column(STRING,default='DRAFT',nullable=False); active=Column(Boolean,default=False,nullable=False)
    package=Column(JSON,nullable=False); revision=Column(Integer,nullable=False,default=1)
    proof=Column(JSON,nullable=True); note=Column(Text,default=''); creator=Column(STRING,nullable=False)
    created_at=Column(STRING,default=now); published_at=Column(STRING); publisher=Column(STRING)
    __mapper_args__={'version_id_col':revision}


class RuleCatalog(Base):
    __tablename__ = 'rule_catalogs'
    rule_id = Column(STRING, ForeignKey('rules.id', ondelete='CASCADE'), primary_key=True)
    kind = Column(String(16), primary_key=True)
    columns = Column(JSON, nullable=False)
    rows = Column(JSON, nullable=False)


class CatalogDraft(Base):
    __tablename__ = 'catalog_drafts'
    source_id = Column(STRING, ForeignKey('rules.id', ondelete='CASCADE'), primary_key=True)
    draft_id = Column(STRING, ForeignKey('rules.id', ondelete='CASCADE'), nullable=False, unique=True)

class Mapping(Base):
    __tablename__='mappings'
    id=Column(STRING,primary_key=True,default=uid); name=Column(STRING,nullable=False)
    warehouse=Column(STRING,ForeignKey('warehouses.code'),nullable=True)
    config=Column(JSON,nullable=False); creator=Column(STRING); created_at=Column(STRING,default=now)

ACTIVE_RULE_INDEX=Index('uq_rules_active_scope',Rule.scope,Rule.scope_code,unique=True,sqlite_where=Rule.active.is_(True),postgresql_where=Rule.active.is_(True)).ddl_if(dialect=('sqlite','postgresql'))
from sqlalchemy import text as sql_text
MYSQL_ACTIVE_RULE_INDEX=Index('uq_rules_active_scope_mysql',Rule.scope,Rule.scope_code,sql_text('(CASE WHEN active = 1 THEN 1 ELSE NULL END)'),unique=True).ddl_if(dialect='mysql')

class NotificationEvent(Base):
    __tablename__='notification_events'
    id=Column(STRING,primary_key=True,default=uid)
    payload=Column(JSON,nullable=False);state=Column(STRING,default='QUEUED',nullable=False,index=True)
    attempts=Column(Integer,default=0,nullable=False);lease=Column(REAL,default=0,nullable=False)
    created_at=Column(STRING,default=now);error=Column(STRING)


class WorkflowMail(Base):
    __tablename__='workflow_mail'
    id=Column(String(64),primary_key=True)
    event_id=Column(String(32),nullable=False)
    recipient_id=Column(STRING,ForeignKey('users.id',ondelete='CASCADE'),nullable=False)
    kind=Column(String(16),nullable=False)
    warehouse=Column(STRING,nullable=False)
    batch_id=Column(STRING,nullable=False); version_id=Column(STRING,nullable=False)
    destination=Column(String(254),nullable=True); payload=Column(JSON,nullable=False)
    state=Column(String(20),nullable=False); attempts=Column(Integer,nullable=False,default=0)
    next_attempt_at=Column(REAL,nullable=False,default=0); lease_until=Column(REAL,nullable=False,default=0)
    lease_token=Column(String(64),nullable=True); last_error=Column(Text,nullable=True)
    created_at=Column(STRING,nullable=False,default=now); sent_at=Column(STRING,nullable=True)
    __table_args__=(Index('ix_workflow_mail_due','state','next_attempt_at'),
                    Index('ix_workflow_mail_lease','state','lease_until'),
                    Index('ix_workflow_mail_recipient','recipient_id','state'))

class Snapshot(Base):
    __tablename__='snapshots'
    id=Column(STRING,primary_key=True,default=uid); warehouse=Column(STRING,ForeignKey('warehouses.code'),nullable=True,index=True)
    name=Column(STRING,nullable=False); as_of=Column(STRING,nullable=False); created_at=Column(STRING,default=now)
    net_mode=Column(STRING,nullable=False); basis=Column(Text,nullable=False); items=Column(JSON,nullable=False)
    source_id=Column(STRING); mapping_id=Column(STRING); creator=Column(STRING,nullable=False)
    digest=Column(STRING,nullable=False)

class Batch(Base):
    __tablename__='batches'
    id=Column(STRING,primary_key=True,default=uid); number=Column(STRING,unique=True,nullable=False)
    title=Column(STRING,nullable=False); warehouse=Column(STRING,ForeignKey('warehouses.code'),nullable=False,index=True)
    period=Column(STRING,nullable=False); owner=Column(STRING,ForeignKey('users.id'),nullable=False)
    state=Column(STRING,nullable=False,default='DRAFT',index=True); current_id=Column(STRING)
    created_at=Column(STRING,default=now); updated_at=Column(STRING,default=now)

class Version(Base):
    __tablename__='versions'
    id=Column(STRING,primary_key=True,default=uid); batch_id=Column(STRING,ForeignKey('batches.id'),nullable=False,index=True)
    seq=Column(Integer,nullable=False); revision=Column(Integer,nullable=False,default=1)
    state=Column(STRING,nullable=False,default='DRAFT'); snapshot_id=Column(STRING,ForeignKey('snapshots.id'),nullable=True)
    reviewer_id=Column(STRING,nullable=True)
    reviewer_name=Column(STRING,nullable=True)
    rule_id=Column(STRING,ForeignKey('rules.id'),nullable=False); items=Column(JSON,nullable=False)
    row_counts=Column(JSON(none_as_null=True))
    created_at=Column(STRING,default=now); submitted_at=Column(STRING); finalized_at=Column(STRING)
    __table_args__=(UniqueConstraint('batch_id','seq'),)
    __mapper_args__={'version_id_col':revision}

@event.listens_for(Version, 'before_insert')
@event.listens_for(Version, 'before_update')
def store_row_counts(mapper, connection, version):
    from sqlalchemy import inspect
    if inspect(version).attrs['items'].history.has_changes():
        from .services import summary
        from sqlalchemy.orm.attributes import flag_modified
        version.row_counts = summary(version.items)
        # A legacy returned draft can already have these counts projected in memory.
        flag_modified(version,'row_counts')


def backfill_row_counts(connection):
    """Upgrade previous installations one version at a time, including offline migrations."""
    from .services import summary
    table = Version.__table__
    missing = table.c.row_counts.is_(None)
    while ids := connection.scalars(select(table.c.id).where(missing).limit(64)).all():
        for version_id in ids:
            items = connection.scalar(select(table.c['items']).where(table.c.id == version_id))
            connection.execute(table.update().where(table.c.id == version_id, missing).values(row_counts=summary(items)))


class PlanHistoryEntry(Base):
    __abstract__ = True
    version_id = Column(STRING, ForeignKey('versions.id'), primary_key=True)
    revision = Column(Integer, primary_key=True)
    actor_id = Column(STRING, nullable=False)
    label = Column(STRING, nullable=False)
    row_count = Column(Integer, nullable=False)
    payload = Column(LargeBinary().with_variant(mysql.LONGBLOB(), 'mysql'), nullable=False)


class PlanUndo(PlanHistoryEntry):
    __tablename__ = 'plan_undo'


class PlanRedo(PlanHistoryEntry):
    __tablename__ = 'plan_redo'


class Audit(Base):
    __tablename__='audit'
    id=Column(STRING,primary_key=True,default=uid); user_id=Column(STRING,nullable=False)
    action=Column(STRING,nullable=False); warehouse=Column(STRING,index=True); batch_id=Column(STRING,index=True)
    version_id=Column(STRING); detail=Column(JSON,nullable=False); created_at=Column(STRING,default=now)


class MaterialEvent(Base):
    """One affected line of a committed business audit event."""
    __tablename__ = 'material_events'
    audit_id = Column(STRING, ForeignKey('audit.id'), primary_key=True)
    row_id = Column(STRING, primary_key=True)
    batch_id = Column(STRING, nullable=False)
    version_id = Column(STRING, nullable=False)
    material_key = Column(String(64), nullable=False)
    code = Column(Text, nullable=False)
    name = Column(Text, nullable=False)
    operation = Column(String(12), nullable=False)
    before = Column(JSON, nullable=False)
    after = Column(JSON, nullable=False)
    snapshot = Column(LargeBinary().with_variant(mysql.LONGBLOB(), 'mysql'))
    __table_args__ = (Index('ix_material_event_lookup', 'batch_id', 'material_key'),)

class Notification(Base):
    __tablename__='notifications'
    id=Column(STRING,primary_key=True,default=uid); user_id=Column(STRING,ForeignKey('users.id'),nullable=False,index=True)
    batch_id=Column(STRING,nullable=False); warehouse=Column(STRING,nullable=False)
    kind=Column(STRING); version_id=Column(STRING); occurred_at=Column(STRING)
    __table_args__=(Index('ix_notice_inbox','user_id','created_at'),Index('ix_notice_version','user_id','version_id'))
    text=Column(Text,nullable=False); seen=Column(Boolean,default=False,nullable=False); created_at=Column(STRING,default=now)

class Job(Base):
    __tablename__='jobs'
    id=Column(STRING,primary_key=True,default=uid); kind=Column(STRING,nullable=False)
    user_id=Column(STRING,nullable=False); warehouse=Column(STRING,nullable=False,index=True)
    state=Column(STRING,default='QUEUED',nullable=False,index=True); payload=Column(JSON,nullable=False)
    result=Column(JSON); error=Column(Text); lease=Column(REAL,default=0,nullable=False)
    attempts=Column(Integer,default=0,nullable=False); created_at=Column(STRING,default=now)
    finished_at=Column(STRING); committed_id=Column(STRING)

class Idempotency(Base):
    __tablename__='idempotency'
    key=Column(STRING,primary_key=True); digest=Column(STRING,nullable=False); response=Column(JSON,nullable=False)
    created_at=Column(STRING,default=now)

def _plan_audit_time(db, batch_id):
    # UUIDs cannot order two actions recorded on the same clock tick. Serialize the
    # timestamp with the plan so another worker observes the same handoff boundary.
    conn = db.connection()
    latest = select(Audit.created_at).where(Audit.batch_id==batch_id).order_by(Audit.created_at.desc()).limit(1)
    if conn.dialect.name == 'sqlite':
        if not conn.connection.driver_connection.in_transaction:
            conn.exec_driver_sql('BEGIN IMMEDIATE')
    else:
        conn.execute(select(Batch.id).where(Batch.id==batch_id).with_for_update()).first()
        latest = latest.with_for_update()
    last = conn.scalar(latest) or ''
    for entry in db.new:
        if isinstance(entry, Audit) and entry.batch_id==batch_id and entry.created_at:
            last = max(last, entry.created_at)
    stamp = datetime.now(timezone.utc)
    if last:
        previous = datetime.fromisoformat(last)
        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=timezone.utc)
        stamp = max(stamp, previous + timedelta(microseconds=1))
    return stamp.isoformat(timespec='microseconds')


def audit(db,user,action,warehouse=None,batch=None,version=None,*,material_rows=None,
          material_before=None,material_after=None,include_unchanged=False,**detail):
    detail['request_id']=REQUEST_ID.get()
    capture = material_rows is not None or material_before is not None or material_after is not None
    if batch or capture:
        from .audit_identity import actor_name, role_at_write
        detail['actor_name'] = actor_name(action, detail, user.name)
        role = role_at_write(action, detail, user.roles)
        if role:
            detail['actor_role'] = role
    if capture:
        detail['material_trace'] = 1
    entry=Audit(id=uid(),user_id=user.id,action=action,warehouse=warehouse,batch_id=batch,version_id=version,
                detail=detail,created_at=_plan_audit_time(db,batch) if batch else now())
    db.add(entry)
    if capture:
        from .material_capture import record_lines
        record_lines(db,entry,material_rows,material_before,material_after,include_unchanged)
    logging.getLogger('uvicorn.error').info('audit request=%s batch=%s version=%s action=%s',REQUEST_ID.get(),batch or '-',version or '-',action)

def begin_report_snapshot(db, *, will_write=False):
    # The SQLite driver in legacy mode does not start a transaction for SELECT.
    # Pin the rows and history to the same snapshot while a reviewer can still edit.
    connection = db.connection()
    if connection.dialect.name == 'sqlite' and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql('BEGIN IMMEDIATE' if will_write else 'BEGIN')

def init_db():
    if os.environ.get('PLAN_REVIEW_DEMO','0')=='1':
        Base.metadata.create_all(engine)
    else:
        from sqlalchemy import inspect,text
        if 'alembic_version' not in inspect(engine).get_table_names():
            raise RuntimeError('正式环境请先运行 python -m alembic upgrade head')
        with engine.connect() as db:
            if db.execute(text('SELECT version_num FROM alembic_version')).scalar()!=SCHEMA_REVISION:
                raise RuntimeError('数据库版本与应用不一致，请先完成迁移')
        # Offline SQL migrations defer the per-installation rule conversion until startup.
        with engine.begin() as conn:
            from .standard_1130 import complete_pending_1130
            from .europe_default import apply_pending_reset
            complete_pending_1130(conn)
            apply_pending_reset(conn)
            from .standard_1211 import apply_pending_v4
            apply_pending_v4(conn)
            backfill_row_counts(conn)

@contextmanager
def transaction():
    db=SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback(); raise
    finally:
        db.close()
