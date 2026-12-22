"""Account administration and password management."""

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload

from ..account_email import normalize_email
from ..account_import import inspect_accounts
from ..roles import ROLE_NAMES, ROLE_PROMPT, has_admin_access
from ..api_common import context, once
from ..auth import hasher, password_change, public_user, role, valid_password
from ..db import (
    LoginSession,
    User,
    audit,
    uid,
)
from ..exceptions import demand
from ..workflow_outbox import refresh_recipient_email

router = APIRouter()


@router.get("/user-handover")
def handover_list(source: str = "", ctx=Depends(context, scope="function")):
    from ..handover import pending
    return pending(*ctx, source_id=source)


@router.post("/users/{user_id}/handover")
def handover(user_id: str, data: dict, request: Request, ctx=Depends(context, scope="function")):
    from ..handover import transfer
    db, user = ctx
    role(user, "ADMIN")
    return once(db, user, request, data, lambda: transfer(db, user, user_id, data), replay_conflicts=True)


@router.get("/users")
def users(ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "ADMIN")
    accounts = db.scalars(select(User).options(selectinload(User.avatar)).order_by(User.created_at))
    return [public_user(u) for u in accounts if set(u.warehouses) <= set(user.warehouses)]


@router.post("/users")
def create_user(data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "ADMIN")

    def do():
        validate_user(data, user)
        demand(data.get("username") and data.get("name"), "请填写账号和姓名")
        u = add_user(db, user, data)
        db.flush()
        return public_user(u)

    return once(db, user, request, data, do)


def add_user(db, admin, data):
    password = data.get("password")
    demand(valid_password(password), "初始密码需为 6–200 位")
    account = User(
        id=uid(),
        username=data["username"],
        name=data["name"],
        roles=data["roles"],
        email=account_email(data.get("email")),
        warehouses=data["warehouses"],
        password_hash=hasher.hash(password),
    )
    db.add(account)
    audit(db, admin, "创建用户", target=account.id, roles=account.roles, warehouses=account.warehouses)
    return account


def account_email(value):
    try:
        return normalize_email(value)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/users/bulk/preview")
def preview_users(data: Any = Body(...), ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "ADMIN")
    table = data.get("table") if isinstance(data, dict) else None
    preview, _ = inspect_accounts(db, user, table)
    return {"rows": preview}


@router.post("/users/bulk")
def create_users(request: Request, data: Any = Body(...), ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "ADMIN")
    table = data.get("table") if isinstance(data, dict) else None
    demand(isinstance(table, str) and len(table) <= 256_000, "请提供有效的账号表")

    def do():
        preview, accounts = inspect_accounts(db, user, table)
        demand(len(accounts) == len(preview), {"message": "请核对标记行后重新提交", "rows": preview})
        for account in accounts:
            add_user(db, user, account)
        db.flush()
        return {"created": len(accounts)}

    # The random request key salts the stored digest, which covers the entire import including passwords.
    return once(db, user, request, {"table": table, "nonce": request.headers.get("Idempotency-Key")}, do)


def validate_user(data, user):
    roles = data.get("roles")
    demand(
        isinstance(roles, list) and len(roles) == 1 and isinstance(roles[0], str) and roles[0] in ROLE_NAMES,
        ROLE_PROMPT,
    )
    demand(
        isinstance(data.get("warehouses"), list) and set(data["warehouses"]) <= set(user.warehouses),
        "不能授予当前管理范围以外的仓库权限",
        403,
    )


@router.patch("/users/{user_id}")
def edit_user(user_id: str, data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "ADMIN")
    target = db.get(User, user_id)
    demand(target is not None, "账号不存在", 404)
    demand(set(target.warehouses) <= set(user.warehouses), "不在当前管理范围", 403)
    roles = data.get("roles", target.roles)
    warehouses = data.get("warehouses", target.warehouses)
    if "roles" in data or "warehouses" in data:
        validate_user({"roles": roles, "warehouses": warehouses}, user)
    active = bool(data.get("active", target.active))
    if target.id == user.id:
        demand(active and has_admin_access(roles), "不能停用自己的管理权限")
    if "email" in data:
        email = account_email(data["email"])
        if email != target.email:
            target.email = email
            refresh_recipient_email(db, target)
            audit(db, user, "修改通知邮箱", target=target.id)
    if (
        data.get("password")
        or set(target.roles) != set(roles)
        or set(target.warehouses) != set(warehouses)
        or target.active != active
    ):
        target.roles = roles
        target.warehouses = warehouses
        target.active = active
        if data.get("password"):
            password_change(db, target, data["password"])
        db.execute(delete(LoginSession).where(LoginSession.user_id == target.id))
        audit(
            db,
            user,
            "修改用户授权",
            target=target.id,
            roles=target.roles,
            warehouses=target.warehouses,
            active=target.active,
        )
    return public_user(target)


@router.post("/password")
def change_password(data: dict, ctx=Depends(context, scope="function")):
    db, user = ctx
    from argon2.exceptions import VerificationError

    current = data.get("current_password")
    try:
        valid = isinstance(current, str) and hasher.verify(user.password_hash, current)
    except VerificationError:
        valid = False
    demand(valid, "当前密码不正确", 403)
    new_password = data.get("password")
    demand(new_password != user.username, "新密码不能与登录账号相同")
    demand(new_password != current, "新密码与当前密码相同")
    password_change(db, user, new_password)
    audit(db, user, "修改密码")
    return {"ok": True}
