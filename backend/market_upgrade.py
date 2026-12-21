"""One-time extension for installations with the original European catalog."""

from sqlalchemy import delete, select

from .db import Audit, LoginSession, User, Warehouse, begin_report_snapshot
from .markets import market_key, warehouse_config
from .roles import account_role

PREVIOUS_MARKETS = frozenset("NL UK DE IT FR ES PL CH SE UZ".split())


def register_hungary(db):
    # Serialize concurrent web starts, including SQLite where FOR UPDATE is ignored.
    begin_report_snapshot(db, will_write=True)
    catalog = db.scalars(select(Warehouse).with_for_update()).all()
    markets = {market_key(w.market) for w in catalog}
    if "HU" in markets or not PREVIOUS_MARKETS <= markets:
        return
    target = next((w for w in warehouse_config() if w["market"] == "HU"), None)
    if not target or any(w.code.upper() == target["code"].upper() for w in catalog):
        return  # Keep a custom configuration or a locally assigned code intact.

    previous = {w.code for w in catalog if market_key(w.market) in PREVIOUS_MARKETS}
    users = db.scalars(select(User).where(User.active.is_(True)).with_for_update())
    admins = [u for u in users if account_role(u) == "ADMIN" and previous <= set(u.warehouses)]
    if not admins:
        return  # A split administration needs an explicit choice via --extend-markets.

    code = target["code"]
    db.add(Warehouse(**target))
    for admin in admins:
        admin.warehouses = list(dict.fromkeys([*admin.warehouses, code]))
    ids = [u.id for u in admins]
    db.execute(delete(LoginSession).where(LoginSession.user_id.in_(ids)))
    db.add(Audit(user_id="market-upgrade", action="扩展计划审核市场", warehouse=code,
                 detail={"warehouses": [code], "granted_to": ids}))
