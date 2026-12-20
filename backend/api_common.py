import hashlib
from anyio import CapacityLimiter
from anyio.lowlevel import RunVar
from fastapi import Request, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from .db import transaction, Idempotency
from .auth import authenticate
from .rules import fingerprint

_file_slots = RunVar("plan_review_sqlite_file_slots")


async def file_request_slot():
    """Limit simultaneous large file transactions on SQLite's single writer.

    Wait before opening a database session or taking a thread. Other requests,
    including review decisions, can still get a connection during a burst.
    """
    from .db import engine
    if engine.dialect.name != "sqlite":
        yield
        return
    slots = _file_slots.get(None)
    if slots is None:
        slots = CapacityLimiter(2)
        _file_slots.set(slots)
    async with slots:
        yield


def context(request:Request):
    with transaction() as db:
        user,session=authenticate(db,request,request.method not in ('GET','HEAD','OPTIONS'))
        yield db,user

def once(db,user,request,data,action,*,on_replay=None,replay_conflicts=False):
    token=request.headers.get('Idempotency-Key','')
    if not token or len(token)>100:raise HTTPException(422,'缺少有效的操作标识，请刷新重试')
    key=hashlib.sha256((user.id+request.url.path+token).encode()).hexdigest()
    digest=fingerprint(data)
    def replay(saved):
        if on_replay is not None:
            on_replay()
        if saved.digest!=digest:raise HTTPException(409,'相同操作标识对应不同内容')
        return saved.response
    saved=db.get(Idempotency,key)
    if saved:
        return replay(saved)
    try:
        result=action()
        db.add(Idempotency(key=key,digest=digest,response=result))
        db.flush()
        return result
    except (HTTPException,StaleDataError,IntegrityError) as exc:
        if not replay_conflicts or (isinstance(exc,HTTPException) and exc.status_code not in (404,409)):
            raise
        # A concurrent request with this key may have updated or deleted the record before our read.
        # Read its result in a fresh transaction, including on MySQL REPEATABLE READ.
        db.rollback()
        saved=db.get(Idempotency,key)
        if saved:
            return replay(saved)
        raise
