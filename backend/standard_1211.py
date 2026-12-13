"""Activate V4 as a new rule version. Existing plan/version foreign keys stay pinned."""

from sqlalchemy import insert, literal, select, update

from .markets import EUROPE, MARKET_NAMES, market_key
from .models import Audit, Rule, RuleCatalog, Warehouse, now, uid
from .rules import default_package, upgrade_to_v4
from .v4 import FIRST_REVISION, MODEL, is_v4

MARKER = "europe-v4-1211-0021"
PENDING = "待启用 V4-1211"


def publish(conn, actor, source=None):
    rules, catalogs = Rule.__table__, RuleCatalog.__table__
    stamp, ident = now(), uid()
    scope, code = (source.scope, source.scope_code) if source else ("DEFAULT", EUROPE)
    if source:
        conn.execute(
            update(rules).where(rules.c.id == source.id).values(active=False, revision=rules.c.revision + 1)
        )
    package = upgrade_to_v4(source.package) if source else default_package(MODEL)
    legacy = actor == "migration-0021"
    if legacy:
        package["v4_revision"] = FIRST_REVISION
    base = "欧洲通用标准" if scope == "DEFAULT" and not source else source.name
    if not legacy and source and is_v4(source.package):
        base = base.removesuffix(" · V4 · 12.11")
    name = base[:80] + (" · V4 · 12.11" if legacy else " · V4 · 12.12")
    conn.execute(
        insert(rules).values(
            id=ident,
            name=name[:100],
            scope=scope,
            scope_code=code,
            state="PUBLISHED",
            active=True,
            package=package,
            revision=1,
            creator=actor,
            publisher=actor,
            created_at=stamp,
            published_at=stamp,
            note="按 1211 原表首审，调整后海运量用于试算建议"
            if legacy
            else "按计算结果保留 0 下限，调整后海运量仅用于试算",
        )
    )
    if source:
        conn.execute(
            insert(catalogs).from_select(
                ["rule_id", "kind", "columns", "rows"],
                select(literal(ident), catalogs.c.kind, catalogs.c.columns, catalogs.c.rows).where(
                    catalogs.c.rule_id == source.id
                ),
            )
        )
    return ident


def ensure_current_default(conn, actor):
    rules = Rule.__table__
    current = (
        conn.execute(
            select(rules).where(
                rules.c.scope == "DEFAULT",
                rules.c.scope_code == EUROPE,
                rules.c.active.is_(True),
                rules.c.state == "PUBLISHED",
            )
        )
        .mappings()
        .first()
    )
    return (current.id, False) if current else (publish(conn, actor), True)


def apply_pending_v4(conn):
    audit, rules = Audit.__table__, Rule.__table__
    claimed = conn.execute(
        update(audit).where(audit.c.id == MARKER, audit.c.action == PENDING).values(action="启用 V4-1211")
    )
    if not claimed.rowcount:
        return
    warehouses = {
        code
        for code, market in conn.execute(select(Warehouse.code, Warehouse.market))
        if market_key(market) in MARKET_NAMES
    }
    changes = {}
    active = (
        conn.execute(select(rules).where(rules.c.state == "PUBLISHED", rules.c.active.is_(True)))
        .mappings()
        .all()
    )
    for rule in active:
        applies = (
            rule.scope == "DEFAULT"
            and rule.scope_code == EUROPE
            or rule.scope == "MARKET"
            and market_key(rule.scope_code) in MARKET_NAMES
            or rule.scope == "WAREHOUSE"
            and rule.scope_code in warehouses
        )
        if applies and not is_v4(rule.package):
            changes[rule.id] = publish(conn, "migration-0021", rule)
    created = None
    if warehouses:
        ident, added = ensure_current_default(conn, "migration-0021")
        if added:
            created = ident
    conn.execute(
        update(audit)
        .where(audit.c.id == MARKER)
        .values(detail={"rule_versions": changes, "created_default": created})
    )
