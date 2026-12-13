"""Login, user preferences and warehouse selection."""

import os
import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from ..api_common import context
from ..auth import authenticate, hash_token, login, public_user
from ..db import LoginSession, UserAvatar, Warehouse, audit, transaction
from ..markets import EUROPE, MARKET_NAMES, market_key, ordered_warehouses
from ..personas import REVISION as AVATAR_REVISION
from ..personas import SOURCE as AVATAR_SOURCE
from ..personas import CustomChoice, PresetChoice
from ..settings import BASE_PATH, DEMO, DEPLOY_ENV

router = APIRouter()


@router.get("/session-state")
def session_state(request: Request):
    with transaction() as db:
        try:
            user, session = authenticate(db, request)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            return {"user": None, "csrf": "", "demo": DEMO}
        return {"user": public_user(user), "csrf": session.csrf, "demo": DEMO}


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


attempts = defaultdict(list)


@router.post("/sessions")
def sessions(body: LoginBody, request: Request, response: Response):
    key = (request.client.host if request.client else "", body.username)
    attempts[key] = [t for t in attempts[key] if t > time.time() - 600]
    if len(attempts[key]) >= 8:
        raise HTTPException(429, "登录尝试过多，请十分钟后再试")
    attempts[key].append(time.time())
    with transaction() as db:
        user, token, csrf = login(db, body.username, body.password)
        audit(db, user, "登录")
        desktop_http = (
            DEPLOY_ENV == "local"
            and os.environ.get("PLAN_REVIEW_DESKTOP_LOOPBACK") == "1"
            and request.url.scheme == "http"
            and request.client
            and request.client.host in ("127.0.0.1", "::1")
        )
        response.set_cookie(
            "plan_session",
            token,
            httponly=True,
            samesite="strict",
            secure=not (DEMO or desktop_http),
            max_age=28800,
            path=BASE_PATH,
        )
        attempts.pop(key, None)
        return {"user": public_user(user), "csrf": csrf}


@router.get("/me")
def me(request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    _, session = authenticate(db, request)
    return {"user": public_user(user), "csrf": session.csrf, "demo": DEMO}


@router.patch("/profile/avatar")
def update_avatar(choice: PresetChoice | CustomChoice, ctx=Depends(context, scope="function")):
    db, user = ctx
    if isinstance(choice, PresetChoice) and choice.avatar_preset == "blank":
        db.execute(delete(UserAvatar).where(UserAvatar.user_id == user.id))
        db.expire(user, ["avatar"])
        return public_user(user)
    if isinstance(choice, CustomChoice):
        preset, config = "plan", choice.avatar_config.model_dump()
    else:
        preset, config = choice.avatar_preset, None
    values = {"preset": preset, "source": AVATAR_SOURCE, "revision": AVATAR_REVISION, "config": config}
    # A single upsert keeps simultaneous first saves from creating duplicate preferences.
    if db.get_bind().dialect.name == "mysql":
        statement = (
            mysql_insert(UserAvatar).values(user_id=user.id, **values).on_duplicate_key_update(**values)
        )
    else:
        statement = (
            sqlite_insert(UserAvatar)
            .values(user_id=user.id, **values)
            .on_conflict_do_update(index_elements=[UserAvatar.user_id], set_=values)
        )
    db.execute(statement)
    return public_user(user)


@router.delete("/sessions/current")
def logout(request: Request, response: Response, ctx=Depends(context, scope="function")):
    db, user = ctx
    db.execute(
        delete(LoginSession).where(
            LoginSession.token_hash == hash_token(request.cookies.get("plan_session", ""))
        )
    )
    response.delete_cookie("plan_session", path=BASE_PATH)
    return {"ok": True}


@router.get("/warehouses")
def warehouses(ctx=Depends(context, scope="function")):
    db, user = ctx
    allowed = db.scalars(select(Warehouse).where(Warehouse.code.in_(user.warehouses)))
    return [
        {
            "code": w.code,
            "name": w.name,
            "market": w.market,
            "market_name": MARKET_NAMES.get(market_key(w.market), w.market),
            "region": EUROPE if market_key(w.market) in MARKET_NAMES else None,
        }
        for w in ordered_warehouses(allowed)
    ]
