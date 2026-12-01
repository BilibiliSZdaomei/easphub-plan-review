from sqlalchemy import select

from backend.db import Rule, SessionLocal, Version, Warehouse
from backend.rules import is_v3_1130
from backend.services import active_rule
from backend.standard_1130 import publish_v3_1130
from test_api import P, clients, post


def test_installation_preserves_pinned_versions_and_replaces_manual_keywords(clients):
    planner,reviewer,admin,_=clients
    with SessionLocal.begin() as db:
        versions={v.id:v.rule_id for v in db.scalars(select(Version))}
        old={r.id:r.package for r in db.scalars(select(Rule))}
        publish_v3_1130(db.connection())
        publish_v3_1130(db.connection())
    with SessionLocal() as db:
        assert versions and versions=={v.id:v.rule_id for v in db.scalars(select(Version))}
        assert all(db.get(Rule,i).package==package for i,package in old.items())
        codes=db.scalars(select(Warehouse.code)).all()
        assert codes and all(is_v3_1130(active_rule(db,code).package) for code in codes)
        default=active_rule(db,'UK_MAIN')
        source_id=default.id
    draft=post(admin,'/rules',{'source_id':source_id,'scope':'WAREHOUSE','scope_code':'UK_MAIN'}).json()
    draft['package']['keywords']['maintenance'].append('试验润滑剂')
    saved=admin.patch(P+f"/rules/{draft['id']}",json={'package':draft['package'],'revision':draft['revision']})
    assert saved.status_code==422
    with SessionLocal() as db:
        assert '试验润滑剂' not in db.get(Rule,draft['id']).package['keywords']['maintenance']
