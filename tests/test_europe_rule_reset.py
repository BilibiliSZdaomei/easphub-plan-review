from sqlalchemy import create_engine, insert, select
from sqlalchemy.orm import Session

from backend.db import Audit, Base, Batch, CatalogDraft, Rule, RuleCatalog, User, Version, Warehouse
from backend.europe_default import MARKER, PENDING, apply_pending_reset
from backend.markets import warehouse_config
from backend.rules import MODEL_V3, default_package, is_v3_1130
from backend.services import active_rule


def rule(key, scope, code, state='PUBLISHED', active=True):
    return Rule(id=key, name=key, scope=scope, scope_code=code, state=state,
                active=active, creator='setup', package=default_package(MODEL_V3))


def test_reset_keeps_pinned_rules_drafts_and_sheets_then_accepts_later_overrides():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        warehouses = warehouse_config()
        db.add_all(Warehouse(**w) for w in [*warehouses, dict(code='NY', name='NY', market='US')])
        db.add_all([rule('eu', 'DEFAULT', 'EUROPE'), rule('uk', 'MARKET', 'UK'),
                    rule('fr', 'WAREHOUSE', 'FR_NSC'), rule('gb-draft', 'MARKET', 'GB', 'DRAFT', False),
                    rule('gb-old', 'MARKET', 'GB', 'PUBLISHED', False), rule('us', 'WAREHOUSE', 'NY')])
        db.add(User(id='planner', username='p', name='p', roles=['PLANNER'], warehouses=['UK_MAIN'], password_hash='unused'))
        db.flush()
        batch = Batch(id='batch',number='test',title='test',warehouse='UK_MAIN',period='2026-12',owner='planner')
        db.add(batch)
        db.flush()
        db.add(Version(id='pinned', batch_id=batch.id, seq=1, rule_id='uk', items=[]))
        db.add(RuleCatalog(rule_id='gb-draft', kind='maintenance', columns=['物料描述'], rows=[{'id':'r','values':{'物料描述':'测试'}}]))
        db.add(CatalogDraft(source_id='uk',draft_id='gb-draft'))
        db.add(Audit(id=MARKER,user_id='migration-0017',action=PENDING,detail={}))
        db.flush()
        apply_pending_reset(db.connection())
        db.expire_all()
        assert all(active_rule(db, w['code']).id=='eu' for w in warehouses)
        assert active_rule(db, 'NY').id=='us'
        assert db.get(Version, 'pinned').rule_id=='uk'
        assert db.get(Rule,'uk').state==db.get(Rule,'fr').state=='DISABLED'
        assert db.get(Rule,'gb-draft').state=='ARCHIVED' and db.get(Rule,'gb-old').state=='PUBLISHED'
        assert db.get(RuleCatalog, ('gb-draft','maintenance')).rows[0]['id']=='r'
        assert db.get(CatalogDraft, 'uk') is None
        db.add(rule('new-uk','MARKET','UK'))
        db.flush()
        apply_pending_reset(db.connection())
        assert active_rule(db,'UK_MAIN').id=='new-uk'
        assert db.scalar(select(Rule).where(Rule.scope_code=='EUROPE')).revision==1


def test_reset_creates_missing_europe_from_legacy_default_including_catalogs():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Warehouse(code='LONDON', name='London', market='GB'))
        db.add(rule('legacy','DEFAULT','UK'))
        db.add(rule('local','WAREHOUSE','LONDON'))
        db.flush()
        db.add(RuleCatalog(rule_id='legacy', kind='maintenance', columns=['Description'], rows=[]))
        db.execute(insert(Audit).values(id=MARKER,user_id='migration-0017',action=PENDING,detail={}))
        db.flush()
        apply_pending_reset(db.connection())
        shared=active_rule(db,'LONDON')
        assert shared.scope_code=='EUROPE' and is_v3_1130(shared.package)
        assert db.get(RuleCatalog, (shared.id,'maintenance')).columns==['Description']
        assert db.get(RuleCatalog, ('legacy','maintenance')).columns==['Description']
