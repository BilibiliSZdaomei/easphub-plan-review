"""One-time activation of zero-preserving V4 rules, keeping old plan bindings."""

from sqlalchemy import select, update

from .models import Audit, Rule
from .standard_1211 import publish
from .v4 import FIRST_REVISION, is_v4

MARKER = "v4-zero-lower-0022"
PENDING = "待启用 V4-1212"
ACTOR = "migration-0022"


def apply_pending_zero(conn):
    audit, rules = Audit.__table__, Rule.__table__
    claimed = conn.execute(
        update(audit).where(audit.c.id == MARKER, audit.c.action == PENDING).values(action="启用 V4-1212")
    )
    if not claimed.rowcount:
        return
    active = (
        conn.execute(
            select(rules).where(rules.c.state == "PUBLISHED", rules.c.active.is_(True)).with_for_update()
        )
        .mappings()
        .all()
    )
    changed = {}
    for source in active:
        if is_v4(source.package) and source.package["v4_revision"] == FIRST_REVISION:
            changed[source.id] = publish(conn, ACTOR, source)
    conn.execute(update(audit).where(audit.c.id == MARKER).values(detail={"rule_versions": changed}))
