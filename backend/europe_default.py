"""Install the shared European baseline and retire pre-0017 European overrides once."""

from sqlalchemy import delete, insert, literal, select, update

from .markets import EUROPE, EUROPE_V3_RULE_NAME, LEGACY_DEFAULT, MARKET_NAMES, market_key
from .models import Audit, CatalogDraft, Rule, RuleCatalog, Warehouse, now, uid
from .rules import MODEL_V3, default_package, upgrade_to_v3_1130

MARKER = "europe-defaults-0017"
PENDING = "待切换全欧默认标准"


def ensure_europe_default(conn, actor):
    """Reuse the published Europe version, or publish a baseline for legacy installations."""
    rules = Rule.__table__
    published = select(rules).where(
        rules.c.scope == "DEFAULT", rules.c.active.is_(True), rules.c.state == "PUBLISHED"
    )
    europe = conn.execute(published.where(rules.c.scope_code == EUROPE)).mappings().first()
    if europe is not None:
        return europe.id, False

    legacy = conn.execute(published.where(rules.c.scope_code == LEGACY_DEFAULT)).mappings().first()
    package = upgrade_to_v3_1130(legacy.package if legacy else default_package(MODEL_V3))
    ident, stamp = uid(), now()
    conn.execute(
        insert(rules).values(
            id=ident,
            name=EUROPE_V3_RULE_NAME,
            scope="DEFAULT",
            scope_code=EUROPE,
            state="PUBLISHED",
            active=True,
            package=package,
            revision=1,
            creator=actor,
            publisher=actor,
            created_at=stamp,
            published_at=stamp,
            note="1130：在库＋未清＋海运＋空运",
        )
    )
    if legacy:
        sheets = RuleCatalog.__table__
        conn.execute(
            insert(sheets).from_select(
                ["rule_id", "kind", "columns", "rows"],
                select(literal(ident), sheets.c.kind, sheets.c.columns, sheets.c.rows).where(
                    sheets.c.rule_id == legacy.id
                ),
            )
        )
    return ident, True


def apply_pending_reset(conn):
    audit, rules, links = Audit.__table__, Rule.__table__, CatalogDraft.__table__
    pending = conn.execute(
        update(audit).where(audit.c.id == MARKER, audit.c.action == PENDING).values(action="切换全欧默认标准")
    )
    if not pending.rowcount:
        return
    warehouses = {
        code
        for code, market in conn.execute(select(Warehouse.code, Warehouse.market))
        if market_key(market) in MARKET_NAMES
    }
    changed = []
    default_id, created = ensure_europe_default(conn, "migration-0017") if warehouses else (None, False)
    candidates = conn.execute(
        select(rules.c.id, rules.c.scope, rules.c.scope_code, rules.c.state).where(
            rules.c.scope.in_(("MARKET", "WAREHOUSE")),
            (rules.c.state == "DRAFT") | ((rules.c.state == "PUBLISHED") & rules.c.active.is_(True)),
        )
    ).all()
    for row in candidates:
        local = (
            row.scope_code in warehouses
            if row.scope == "WAREHOUSE"
            else market_key(row.scope_code) in MARKET_NAMES
        )
        if not local:
            continue
        state = "ARCHIVED" if row.state == "DRAFT" else "DISABLED"
        conn.execute(
            update(rules)
            .where(rules.c.id == row.id)
            .values(state=state, active=False, revision=rules.c.revision + 1)
        )
        source = conn.scalar(select(links.c.source_id).where(links.c.draft_id == row.id))
        if source:
            conn.execute(delete(links).where(links.c.draft_id == row.id))
        changed.append(
            {
                "rule_id": row.id,
                "scope": row.scope,
                "scope_code": row.scope_code,
                "previous_state": row.state,
                "state": state,
                "catalog_source_id": source,
            }
        )
    conn.execute(
        update(audit)
        .where(audit.c.id == MARKER)
        .values(detail={"europe_rule_id": default_id, "created_default": created, "rules": changed})
    )
