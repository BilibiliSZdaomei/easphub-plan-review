"""Activate one versioned standard per existing European rule scope."""

from datetime import datetime, timezone
from hashlib import sha256

from sqlalchemy import insert, select, update


def complete_pending_1130(conn):
    from .models import Audit

    pending = conn.execute(
        update(Audit.__table__)
        .where(Audit.id == "v3-1130-startup", Audit.action == "待启用 1130")
        .values(action="已启用 1130")
    )
    if pending.rowcount:
        publish_v3_1130(conn)


def publish_v3_1130(conn):
    from backend.markets import EUROPE, LEGACY_DEFAULT, MARKET_NAMES, market_key
    from backend.models import Audit, Rule, Warehouse
    from backend.rules import is_v3_1130, upgrade_to_v3_1130

    rules = Rule.__table__
    warehouses = {
        w.code: w.market
        for w in conn.execute(select(Warehouse.code, Warehouse.market))
        if market_key(w.market) in MARKET_NAMES
    }
    if not warehouses:
        return
    active = {
        (r.scope, r.scope_code): r
        for r in conn.execute(
            select(rules).where(rules.c.active.is_(True), rules.c.state == "PUBLISHED")
        ).mappings()
    }
    targets = {
        key: row
        for key, row in active.items()
        if (
            key == ("DEFAULT", EUROPE)
            or (key[0] == "MARKET" and key[1] in warehouses.values())
            or (key[0] == "WAREHOUSE" and key[1] in warehouses)
        )
    }
    if ("DEFAULT", EUROPE) not in targets and ("DEFAULT", LEGACY_DEFAULT) in active:
        targets["DEFAULT", EUROPE] = active["DEFAULT", LEGACY_DEFAULT]
    stamp = datetime.now(timezone.utc).isoformat()
    for (scope, code), source in targets.items():
        if is_v3_1130(source.package):
            continue
        ident = "v3r30-" + sha256(f"{scope}/{code}/{source.id}".encode()).hexdigest()[:32]
        replaces = (scope, code) == (source.scope, source.scope_code)
        if replaces:
            conn.execute(
                update(rules)
                .where(rules.c.id == source.id)
                .values(active=False, revision=rules.c.revision + 1)
            )
        name = source.name.split(" · 11.25 修订")[0][:86] + " · 11.30 修订"
        conn.execute(
            insert(rules).values(
                id=ident,
                name=name,
                scope=scope,
                scope_code=code,
                state="PUBLISHED",
                active=True,
                package=upgrade_to_v3_1130(source.package),
                revision=1,
                note="1130：未清单列；未来库存＝在库＋未清＋海运＋空运。",
                creator="migration-0014",
                published_at=stamp,
                created_at=stamp,
                publisher="migration-0014",
            )
        )
        conn.execute(
            insert(Audit.__table__).values(
                user_id="migration-0014",
                action="启用 1130 标准",
                detail={"rule_id": ident, "source_rule_id": source.id, "replaces": replaces},
                created_at=stamp,
            )
        )
