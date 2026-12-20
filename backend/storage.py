"""Storage housekeeping runs inside the existing worker. No system scheduler required."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import logging
import threading
import time

from fastapi import HTTPException
from sqlalchemy import select

from . import capacity, file_store as store
from .db import DATA, Job, SessionLocal, Version, begin_report_snapshot
from .settings import DEPLOY_ENV
from .storage_inventory import TTL, belongs, category, inspect_files, inventory, timestamp

FILES = DATA / 'files'
HOUR = 3600
LOG = logging.getLogger('uvicorn.error')
_next = 0
_schedule = threading.Lock()


def iso(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


def state():
    path = DATA / 'storage-policy.json'
    if not path.exists():
        return dict(enabled=DEPLOY_ENV in ('company', 'home'), started=None, history=[])
    if not store.regular(path):
        raise ValueError('存储策略文件异常')
    value = json.loads(path.read_bytes())
    if (not isinstance(value, dict) or type(value.get('enabled')) is not bool
            or not isinstance(value.get('history'), list) or 'started' not in value
            or (value['started'] is not None and type(value['started']) not in (int, float))):
        raise ValueError('存储策略无效')
    return value


def save_state(value):
    store.atomic(DATA / 'storage-policy.json', json.dumps(value, ensure_ascii=False).encode())


def backup_report():
    path = DATA / 'upgrade-storage.json'
    if not store.regular(path) or path.stat().st_size > 2048:
        return None
    try:
        info = json.loads(path.read_bytes())
        return {key: int(info[key]) for key in ('count', 'bytes', 'verified_at', 'keep', 'copied')}
    except (ValueError, KeyError, TypeError):
        return None


def summary():
    with SessionLocal() as db:
        info, _, _ = inventory(db, FILES, time.time())
        sqlite = db.bind.dialect.name == 'sqlite'
    status = state()
    started = status.get('started')
    db_size = None
    if sqlite:
        db_size = sum(p.stat().st_size for p in DATA.glob('plan-review.sqlite3*') if store.regular(p))
    return dict(**info, disk=capacity.capacity(), database_bytes=db_size, backup=backup_report(),
                enabled=status['enabled'], auto_after=iso(started + 24*HOUR) if started else None,
                last_check=status.get('last_check'), history=status['history'][:12], ttl=TTL,
                fault=status.get('fault'))


def retire(entry, stamp):
    """First invalidate the job durably. A crash can delay, never precede, expiry."""
    with SessionLocal.begin() as db:
        begin_report_snapshot(db, will_write=True)
        job = db.get(Job, entry.job_id, with_for_update=True)
        if entry.detached:
            return job is None
        if not job or job.committed_id or job.state not in ('DONE', 'FAILED'):
            return False
        payload, result = job.payload, job.result or {}
        name = result.get('file_id') if job.kind == 'export' else payload.get('file_id')
        if name != entry.name or not belongs(name, job.id):
            return False
        if payload.get('storage_expired'):
            return True
        group = category(job.kind, job.state, job.committed_id, result.get('issues'))
        if group != entry.category or timestamp(job.finished_at) != entry.finished or not entry.due(stamp):
            return False
        if job.kind == 'export':
            revision = db.scalar(select(Version.revision).where(Version.id == payload.get('version_id')))
            if not revision or revision != (payload.get('metadata') or {}).get('来源修订号'):
                return False
        # Keep job ownership, lineage, review and usage metrics. Only transient
        # previews and cached copies of exported lines need to leave the DB.
        job.payload = {k: v for k, v in payload.items() if k not in ('items', 'rule_package', 'plan_reference')}
        job.payload['storage_expired'] = iso(stamp)
        if job.kind == 'import':
            job.result = dict(file_hash=result.get('file_hash'), rows=len(result.get('items') or []),
                              issues=(result.get('issues') or [])[:1])
    return True


def remove_files(entries):
    """Recount ALL manifests under the publication lock, including orphaned copies."""
    removed = released = 0
    if not entries:
        return removed, released
    with store.locked(FILES):
        fresh = {e.name: type(e)(e.name, e.category, e.finished) for e in entries}
        info, sizes, counts = inspect_files(FILES, fresh)
        if info['invalid']:
            raise ValueError('文件清单异常，已暂停清理')
        for entry in entries:
            current = fresh[entry.name]
            if not current.stamp or current.stamp != entry.stamp or current.blocks != entry.blocks:
                continue
            path = FILES / entry.name
            if current.packed:
                path = store.part_path(path)
            if not store.regular(path) or path.stat().st_nlink != 1:
                continue
            try:
                path.unlink()
            except PermissionError:
                continue  # An existing download on Windows can pin the file until the next pass.
            removed += 1
            released += current.overhead
            for key in current.blocks:
                counts[key] -= 1
                block = FILES / key
                if not counts[key] and store.regular(block) and block.stat().st_nlink == 1:
                    block.unlink()
                    released += sizes[key]
    return removed, released


def compact(legacy):
    """Only convert digest-verified, committed originals, in small idle batches."""
    if not legacy or capacity.capacity()['free'] < 2 * capacity.GIB:
        return 0
    converted = 0
    for entry in legacy:
        with SessionLocal() as db:
            digest = db.scalar(select(Job.result['file_hash'].as_string()).where(
                Job.id == entry.job_id, Job.committed_id.is_not(None), Job.kind == 'import',
                Job.state == 'DONE', Job.payload['file_id'].as_string() == entry.name))
        if not digest:
            continue
        path = FILES / entry.name
        if not store.regular(path) or path.stat().st_mtime_ns != entry.stamp:
            continue
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest:
            LOG.warning('Stored source checksum mismatch; keeping original job=%s', entry.job_id)
            continue
        store.save(path, data, migrate=True)
        converted += 1
        if converted >= 4:
            break
    return converted


def maintain(*, actor='worker', token=None, mode='auto', stamp=None):
    """Manual operations require a fresh exact preview. Automatic first run is read-only."""
    now = time.time() if stamp is None else stamp
    with store.locked(DATA, name='.maintenance.lock'):
        status = state()
        if not status['started']:
            status['started'] = now
        record = dict(at=iso(now), actor=actor, mode=mode, removed=0, released=0, converted=0)
        if mode in ('pause', 'resume'):
            status['enabled'] = mode == 'resume'
        elif mode in ('auto', 'clean'):
            if mode == 'auto' and not status['enabled']:
                return record
            with SessionLocal() as db:
                info, batch, legacy = inventory(db, FILES, now)
            if info['invalid']:
                raise HTTPException(409, '存储清单存在异常，请核查后再清理。')
            if mode == 'clean' and (not token or token != info['token'] or not batch):
                raise HTTPException(409, '可清理文件已变化，请刷新后重新确认。')
            if mode == 'clean' or now >= status['started'] + 24 * HOUR:
                ready = [entry for entry in batch if retire(entry, now)]
                record['removed'], record['released'] = remove_files(ready)
                if mode == 'auto':
                    record['converted'] = compact(legacy)
            else:
                record['mode'] = 'preview'
            status['last_check'] = iso(now)
            status.pop('fault', None)
            disk = capacity.capacity()
            if disk['level'] != 'ok':
                LOG.warning('Storage %s: %.2f%% used, %s bytes free', disk['level'], disk['percent'], disk['free'])
        else:
            raise HTTPException(422, '无效存储操作')
        if record['mode'] in ('clean', 'pause', 'resume') or record['removed'] or record['converted'] or not status['history']:
            status['history'] = [record, *status['history'][:49]]
        save_state(status)
        return record


def tick():
    global _next
    with _schedule:
        if time.monotonic() < _next:
            return
        _next = time.monotonic() + HOUR
    try:
        maintain()
    except Exception as exc:
        LOG.exception('Storage maintenance stopped')
        try:
            with store.locked(DATA, name='.maintenance.lock'):
                status = state()
                status['fault'] = type(exc).__name__
                save_state(status)
        except Exception:
            LOG.exception('Cannot record storage maintenance error')
