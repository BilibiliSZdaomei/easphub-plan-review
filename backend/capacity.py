"""Admission for file creation only. Ordinary plan edits never pass through these gates."""
import asyncio
import shutil
import threading
from fastapi import HTTPException
from fastapi.responses import JSONResponse

from .db import DATA
from .settings import API_PREFIX, DEPLOY_ENV

GIB = 1024 ** 3
UPLOAD_SLOTS = 2
QUEUE_LIMIT = 8
UNAVAILABLE = '存储空间不足，已暂停新上传和导出。请联系管理员检查存储空间。'
_lock = threading.Lock()
_inflight = 0


def capacity():
    disk = shutil.disk_usage(DATA / 'files')
    used = disk.total - disk.free
    pct = 100 * used / disk.total
    # Desktop workspaces share a system disk with unrelated programs; keep an
    # absolute reserve there. Company and home servers also enforce the 90% cap.
    server = DEPLOY_ENV in ('company', 'home')
    stop = disk.free < GIB or (server and pct >= 90)
    level = 'stop' if stop else 'critical' if pct >= 85 else 'warning' if pct >= 70 else 'ok'
    return dict(total=disk.total, free=disk.free, used=used, percent=round(pct, 2),
                level=level, blocked=stop, server=server, reserve=GIB, slots=UPLOAD_SLOTS)


def require_space():
    if capacity()['blocked']:
        raise HTTPException(507, UNAVAILABLE)


async def gate(request, call_next):
    """Bound requests before Starlette spools the multipart file into /tmp."""
    path = request.url.path.rstrip('/')
    if request.method != "POST" or path not in (API_PREFIX + '/imports', API_PREFIX + '/exports'):
        return await call_next(request)
    if capacity()['blocked']:
        return JSONResponse({'detail': UNAVAILABLE}, 507)
    if path.endswith('/exports'):
        return await call_next(request)
    global _inflight
    busy = JSONResponse({'detail': '上传排队人数较多，请稍后重试。'}, 429, headers={'Retry-After': '10'})
    with _lock:
        if _inflight >= UPLOAD_SLOTS + QUEUE_LIMIT:
            return busy
        _inflight += 1
    try:
        # Worker processes and event loops do not share asyncio semaphores.
        loop = asyncio.get_running_loop()
        state = request.app.state
        if getattr(state, 'upload_loop', None) is not loop:
            state.upload_loop = loop
            state.upload_slots = asyncio.Semaphore(UPLOAD_SLOTS)
        slots = state.upload_slots
        try:
            await asyncio.wait_for(slots.acquire(), 30)
        except TimeoutError:
            return busy
        try:
            return await call_next(request)
        finally:
            slots.release()
    finally:
        with _lock:
            _inflight -= 1
