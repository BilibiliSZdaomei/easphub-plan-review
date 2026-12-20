"""Read-only, reference-aware storage inventory. Unknown files never become cleanup targets."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import re
import zlib

from sqlalchemy import Text, select, type_coerce

from . import file_store as store
from .db import Audit, Job, PlanRedo, PlanUndo, Snapshot, Version

TTL = {'failed': 24, 'pending': 72, 'export': 168}
BATCH_LIMIT = 100
PURGED = '回收站临时文件登记'
ID = re.compile(rb'(?<![a-f0-9])[a-f0-9]{32}(?![a-f0-9])')


def timestamp(value):
    try:
        date = datetime.fromisoformat(value)
        return (date if date.tzinfo else date.replace(tzinfo=timezone.utc)).timestamp()
    except (ValueError, TypeError, OverflowError):
        return None


def belongs(name, job_id):
    return isinstance(name, str) and store.FILE.fullmatch(name) and name.partition('.')[0] == job_id


def category(kind, state, committed, issue):
    if committed or state not in ('DONE', 'FAILED'):
        return 'protected'
    if kind == 'import':
        return 'failed' if state == 'FAILED' or issue else 'pending'
    return 'export' if kind == 'export' and state == 'DONE' else 'protected'


def referenced(db, candidates):
    """Check all versions including trashed plans, all bases and compressed history.
    Stream one document at a time; never construct the domain objects here.
    """
    if not candidates:
        return set()
    seen = set()
    wanted = {s.encode() for s in candidates}
    for model in (Version, Snapshot, PlanUndo, PlanRedo):
        history = model in (PlanUndo, PlanRedo)
        col = model.payload if history else type_coerce(model.items, Text)
        for value in db.scalars(select(col).execution_options(yield_per=1)):
            data = zlib.decompress(value) if history else value.encode() if isinstance(value, str) else value
            seen.update(m[0] for m in ID.finditer(data) if m[0] in wanted)
    return {s.decode() for s in seen}


@dataclass
class Entry:
    name: str
    category: str
    finished: float
    expired: bool = False
    detached: bool = False
    packed: bool = False
    size: int = 0
    overhead: int = 0
    blocks: set = field(default_factory=set)
    stamp: int = 0

    @property
    def job_id(self):
        return self.name[:32]

    def due(self, now):
        return self.category in TTL and (self.expired or self.finished + TTL[self.category] * 3600 <= now)


def records(db):
    bases = set(db.scalars(select(Snapshot.source_id).where(Snapshot.source_id.is_not(None))))
    versions = dict(db.execute(select(Version.id, Version.revision)).all())
    protected = set(bases)
    entries = {}
    payload = Job.payload
    result = Job.result
    # Project scalars: neither the version lines nor the original job previews should
    # be fetched for every single upload on the administrative page.
    query = select(Job.id, Job.state, Job.kind, Job.committed_id, Job.finished_at,
                   payload['file_id'].as_string(), result['file_id'].as_string(),
                   payload['version_id'].as_string(), payload['metadata']['来源修订号'].as_integer(),
                   payload['layout']['file_id'].as_string(), payload['catalog']['file_id'].as_string(),
                   result['issues'][0]['message'].as_string(), payload['storage_expired'].as_string())
    for jid, state, kind, committed, done, source, output, version, revision, layout, catalog, issue, expired in db.execute(query):
        if not expired:
            for name in (source, output, layout, catalog):
                if isinstance(name, str) and store.FILE.fullmatch(name) and not belongs(name, jid):
                    protected.add(name[:32])
        name = output if kind == 'export' else source
        if not belongs(name, jid):
            continue
        group = category(kind, state, committed, issue)
        if group == 'export' and not expired and (
                version not in versions or revision is None or versions[version] != revision):
            group = 'protected'  # The exact historical view may not be reproducible.
        end = timestamp(done)
        entries[name] = Entry(name, group if end else 'protected', end or 0, bool(expired))
    # A purge deletes job rows. Only its explicit server-written receipts justify
    # expiring detached job files, never a guess based on a directory's contents.
    for detail in db.scalars(select(Audit.detail).where(Audit.action == PURGED)):
        for name, group, done in detail['files']:
            if store.FILE.fullmatch(name) and group in TTL and timestamp(done):
                entries.setdefault(name, Entry(name, group, timestamp(done), detached=True))
    for entry in entries.values():
        if entry.job_id in protected:
            entry.category = 'protected'
    return entries


def inspect_files(root, entries):
    store.safe_directory(root)
    sizes, counts, expected, unknown = {}, Counter(), {}, 0
    logical, managed, invalid = 0, 0, 0
    for path in root.iterdir():
        name = path.name
        if not store.regular(path):
            if name.endswith('.parts') or store.BLOCK.fullmatch(name):
                invalid += 1
            unknown += 1
            continue
        info = path.stat()
        sizes[name] = info.st_size
        packed = name.endswith('.parts')
        key = name.removesuffix('.parts')
        if not packed and key not in entries:
            if not store.BLOCK.fullmatch(name) and name != '.blocks.lock':
                unknown += 1
            continue
        try:
            doc = store.manifest(path) if packed else None
        except (ValueError, OSError):
            invalid += 1
            continue
        blocks = set(p[0] for p in doc['parts']) if doc else set()
        for block, length in doc['parts'] if doc else ():
            if expected.setdefault(block, length) != length:
                invalid += 1
        counts.update(blocks)
        if key not in entries:
            unknown += 1
            continue
        entry = entries[key]
        if entry.stamp or info.st_nlink != 1:
            invalid += 1
            continue
        entry.packed = packed
        entry.blocks = blocks
        entry.size = doc['size'] if doc else info.st_size
        entry.overhead = info.st_size
        entry.stamp = info.st_mtime_ns
        managed += info.st_size
        logical += entry.size
    referenced_blocks = set().union(*(e.blocks for e in entries.values()))
    invalid += sum(1 for name in counts if sizes.get(name) != expected[name])
    managed += sum(sizes.get(name, 0) for name in referenced_blocks)
    unused = [name for name in sizes if store.BLOCK.fullmatch(name) and not counts[name]]
    info = dict(files_bytes=sum(sizes.values()), managed_bytes=managed, logical_bytes=logical,
                saved_bytes=max(0, logical - managed), unknown=unknown + len(unused),
                unknown_bytes=max(0, sum(sizes.values()) - managed - sizes.get('.blocks.lock', 0)),
                invalid=invalid)
    return info, sizes, counts


def releasable(batch, sizes, counts):
    removing = Counter()
    for entry in batch:
        removing.update(entry.blocks)
    return sum(e.overhead for e in batch) + sum(
        sizes.get(k, 0) for k, n in removing.items() if counts[k] == n)


def inventory(db, root, now):
    entries = records(db)
    with store.locked(root):
        info, sizes, counts = inspect_files(root, entries)
    candidates = {e.job_id for e in entries.values() if e.stamp and e.due(now)}
    references = referenced(db, candidates)
    totals = {key: dict(count=0, size=0, due=0) for key in (*TTL, 'protected')}
    due, legacy = [], []
    for entry in entries.values():
        if not entry.stamp:
            continue
        if entry.job_id in references:
            entry.category = 'protected'
        group = totals[entry.category]
        group['count'] += 1
        group['size'] += entry.size
        if entry.due(now):
            group['due'] += 1
            due.append(entry)
        elif (not entry.packed and entry.category == 'protected' and entry.name.endswith('.xlsx')
              and store.MIN_PACK <= entry.size <= 32 * 1024**2):
            legacy.append(entry)
    due.sort(key=lambda e: (not e.expired, e.finished, e.name))
    batch = due[:BATCH_LIMIT] if not info['invalid'] else []
    token = sha256(repr([(e.name, e.stamp, e.size, e.category, e.finished) for e in batch]).encode()).hexdigest()
    info.update(categories=totals, eligible=len(due), reclaimable=releasable(due, sizes, counts),
                batch_count=len(batch), batch_bytes=releasable(batch, sizes, counts), token=token,
                legacy_count=len(legacy))
    return info, batch, legacy
