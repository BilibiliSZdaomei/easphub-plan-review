"""Aggregate capacity and reviewed cleanup, restricted to system administrators."""
from fastapi import APIRouter, Depends, Request
from .. import capacity, storage
from ..api_common import context, once
from ..auth import role
from ..db import audit
from ..exceptions import demand

router = APIRouter(prefix="/admin/storage")


@router.get("/capacity")
def disk(ctx=Depends(context, scope="function")):
    role(ctx[1], "ADMIN")
    return capacity.capacity()


@router.get("")
def report(ctx=Depends(context, scope="function")):
    role(ctx[1], "ADMIN")
    return storage.summary()


@router.post("")
def change(data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    role(user, "ADMIN")
    mode = data.get('mode')
    demand(mode in ('clean', 'pause', 'resume') and data.get('confirmed') is True, '请确认存储操作')
    demand(set(data) <= {'mode', 'token', 'confirmed'}, '不支持指定文件或路径')

    def do():
        result = storage.maintain(mode=mode, actor=user.name, token=data.get('token'))
        audit(db, user, '存储管理', **result)
        return result

    return once(db, user, request, data, do)
