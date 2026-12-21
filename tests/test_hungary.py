"""Fresh installs, upgrades and market-scoped access for the Hungarian center."""

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db import Audit, Base, LoginSession, User, Warehouse
from backend.market_upgrade import register_hungary
from backend.markets import warehouse_config
from test_api import P, clients, post
from test_plan_market import checked, grant
from test_plan_rename import details
from test_planner_reference import ok


@pytest.fixture
def old_install():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    catalog = [w for w in warehouse_config() if w["market"] != "HU"]
    # Existing installations may use their own codes or GB in place of UK.
    uk = next(w for w in catalog if w["market"] == "UK")
    uk.update(code="LOCAL-GB", market="GB")
    codes = [w["code"] for w in catalog]
    with Session(engine) as db:
        db.add_all(Warehouse(**w) for w in catalog)
        for key, role, access in [
            ("full", "ADMIN", codes), ("other", "ADMIN", codes),
            ("partial", "ADMIN", codes[:-1]), ("inactive", "ADMIN", codes),
            ("review", "REVIEWER", codes), ("planner", "PLANNER", codes),
        ]:
            db.add(User(id=key, username=key, name=key, roles=[role], warehouses=access,
                        active=key != "inactive", password_hash="unused"))
            db.flush()
            db.add(LoginSession(token_hash=key, user_id=key, csrf="unused", expires=1))
        db.commit()
        yield db, codes
    engine.dispose()


def test_upgrade_only_once_and_only_for_active_full_admins(old_install):
    db, codes = old_install
    register_hungary(db)
    db.commit()
    assert db.get(Warehouse, "HU_MAIN").name == "匈牙利中心仓"
    assert db.get(Warehouse, "LOCAL-GB").market == "GB" and db.get(Warehouse, "UK_MAIN") is None
    for user in db.scalars(select(User)):
        changed = user.id in {"full", "other"}
        assert user.warehouses == (codes[:-1] if user.id == "partial" else codes + (["HU_MAIN"] if changed else []))
        assert (db.get(LoginSession, user.id) is None) == changed
    db.get(User, "other").warehouses = codes  # A subsequent manual revocation must stick.
    db.commit()
    register_hungary(db)
    db.commit()
    assert db.get(User, "other").warehouses == codes
    assert set(db.scalars(select(Audit)).one().detail["granted_to"]) == {"full", "other"}


@pytest.mark.parametrize("case", ["custom-hu", "partial-site", "code-conflict", "split-admin"])
def test_upgrade_leaves_custom_sites_and_permissions_intact(old_install, case):
    db, codes = old_install
    if case == "custom-hu":
        db.add(Warehouse(code="LOCAL-HU", name="Local warehouse", market="hu"))
    elif case == "partial-site":
        db.delete(db.get(Warehouse, codes[-1]))
    elif case == "code-conflict":
        db.add(Warehouse(code="hu_main", name="Local warehouse", market="OTHER"))
    else:
        db.get(User, "full").warehouses = codes[1:]
        db.get(User, "other").warehouses = codes[:-1]
    db.commit()
    before = db.execute(select(Warehouse.code, Warehouse.market, Warehouse.name).order_by(Warehouse.code)).all()
    register_hungary(db)
    db.commit()
    assert before == db.execute(select(Warehouse.code, Warehouse.market, Warehouse.name).order_by(Warehouse.code)).all()
    assert db.scalar(select(Audit.id)) is None
    assert all("HU_MAIN" not in u.warehouses for u in db.scalars(select(User)))


def test_hungary_choices_scope_plan_title_and_country_correction(clients):
    planner, _, admin, _ = clients
    hu = {"code": "HU_MAIN", "market": "HU", "market_name": "匈牙利",
          "name": "匈牙利中心仓", "region": "EUROPE"}
    assert hu in ok(admin.get(P + "/warehouses"))
    assert hu not in ok(planner.get(P + "/warehouses"))
    data = dict(warehouse="HU_MAIN", period="2026-12", replenishment_type="常规", plan_date="2026-12-21")
    assert post(planner, "/batches", data).status_code == 403
    grant(planner, "HU_MAIN", "UK_MAIN")
    plan = details(planner, ok(post(planner, "/batches", data)))
    assert plan["title"].startswith("常规-20261221-匈牙利-")
    assert plan["market_name"] == "匈牙利"
    uk = details(planner, ok(post(planner, "/batches", dict(data, warehouse="UK_MAIN"))))
    url = "/batches/" + uk["id"]
    request = dict(current_id=uk["current_id"], revision=uk["revision"], warehouse="HU_MAIN")
    target, = ok(planner.get(P + url + "/countries", params=request))["destinations"]
    assert (target["code"], target["name"], target["market"]) == ("HU_MAIN", "匈牙利中心仓", "匈牙利")
    preview, confirmed = checked(planner, url, request)
    assert preview["suggested_title"] == plan["title"]
    moved = ok(post(planner, url + "/country", dict(confirmed, update_title=True)))
    assert moved["title"] == plan["title"] and details(planner, uk)["warehouse"] == "HU_MAIN"
    table = "账号,姓名,初始密码,角色,授权仓库\nfirst,示例一,unused,计划员,匈牙利中心仓\nsecond,示例二,unused,复审员,hu_main"
    rows = ok(post(admin, "/users/bulk/preview", {"table": table}))["rows"]
    assert len(rows) == 2 and all(r["warehouses"] == ["HU_MAIN"] and not r["issues"] for r in rows)
