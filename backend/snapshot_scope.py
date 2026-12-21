"""Europe is a shared data scope, not a warehouse where plans can be placed."""
from fastapi import HTTPException
from sqlalchemy import select, or_
from sqlalchemy.orm import load_only

from .auth import scope
from .db import Warehouse, Rule
from .markets import EUROPE, MARKET_NAMES, market_key


def european_codes(db):
    return {w.code for w in db.scalars(select(Warehouse)) if market_key(w.market) in MARKET_NAMES}


def shared_access(db,user):
    codes=european_codes(db)
    granted=set(user.warehouses)
    return bool(codes & granted), bool(codes and codes<=granted)


def authorize(db,user,code,*,write=False):
    if code!=EUROPE:
        scope(user,code)
        return
    read_all,write_all=shared_access(db,user)
    if not (write_all if write else read_all):
        raise HTTPException(403,'发布全欧数据需要全部欧洲仓库权限' if write else '没有欧洲仓库的数据权限')


def stored(code):
    return None if code==EUROPE else code


def visible(column,db,user):
    own=column.in_(user.warehouses)
    return or_(own,column.is_(None)) if shared_access(db,user)[0] else own


def applicable(db,snapshot,warehouse):
    return snapshot is not None and (snapshot.warehouse==warehouse or
           (snapshot.warehouse is None and warehouse in european_codes(db)))


def regional_rule(db,*,lock=False,header_only=False):
    for code in (EUROPE,'UK'):
        lookup=select(Rule).where(Rule.active.is_(True),Rule.state=='PUBLISHED',Rule.scope=='DEFAULT',Rule.scope_code==code)
        if header_only:
            lookup=lookup.options(load_only(Rule.id, Rule.name))
        if lock:
            lookup=lookup.with_for_update(read=True).execution_options(populate_existing=True)
        rule=db.scalar(lookup)
        if rule:return rule
    return None

