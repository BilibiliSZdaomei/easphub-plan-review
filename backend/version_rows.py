"""Committed plan rows for read-only projections and copy-on-write review decisions."""
from collections import OrderedDict
import json
import sys
from threading import Lock

from fastapi import HTTPException
from sqlalchemy import Text, event, inspect, select, type_coerce
from sqlalchemy.orm.attributes import set_committed_value

from .db import SessionLocal, Version


class RevisionRows:
    """Bound by source JSON size as well as entry count, independently in each worker."""
    def __init__(self, byte_limit=24*1024*1024, entry_limit=32):
        self.entries=OrderedDict()
        self.byte_limit=byte_limit
        self.entry_limit=entry_limit
        self.size=0
        self.lock=Lock()

    def get(self,key):
        with self.lock:
            cached=self.entries.get(key)
            if cached is not None:
                self.entries.move_to_end(key)
                return cached
        return None

    def put(self,key,rows,size):
        if size>self.byte_limit:
            return
        with self.lock:
            if key in self.entries:
                return
            self.entries[key]=(rows,size)
            self.size+=size
            while self.size>self.byte_limit or len(self.entries)>self.entry_limit:
                _,(_,evicted_size)=self.entries.popitem(last=False)
                self.size-=evicted_size


_cache=RevisionRows()


def cached_rows(db,version):
    entry=_cache.get((db.get_bind(),version.id,version.revision))
    return entry[0] if entry is not None else None


def hydrate_read_rows(db,versions,*,locked=False):
    """Call after authorization, only when callers treat all existing rows as immutable."""
    engine=db.get_bind()
    missing={}
    for version in versions:
        if 'items' not in inspect(version).unloaded:
            continue
        rows=cached_rows(db,version)
        if rows is None:
            missing[version.id]=version
        else:
            set_committed_value(version,'items',rows)
    if not missing:
        return
    # Fetch only the payload. One round trip also serves a chunk of report versions.
    stmt=select(Version.id,Version.revision,type_coerce(Version.items,Text)).where(Version.id.in_(missing))
    if locked:
        stmt=stmt.with_for_update()
    for vid,revision,payload in db.execute(stmt):
        version=missing.pop(vid)
        if revision!=version.revision:
            raise HTTPException(409,'计划已更新，请刷新')
        rows=json.loads(payload)
        key=(engine,vid,revision)
        size=sys.getsizeof(payload)
        if locked:
            # A writer can already have flushed earlier work in the same transaction.
            db.info['review_row_base']=(key,size)
        else:
            _cache.put(key,rows,size)
        set_committed_value(version,'items',rows)
    if missing:
        raise HTTPException(409,'计划已更新，请刷新')


def stage_review_rows(db,version,old_revision,old_rows,positions):
    # Only the decision objects changed. Use their size delta without serializing the full plan.
    engine=db.get_bind()
    key=(engine,version.id,old_revision)
    entry=_cache.get(key)
    if entry is None:
        base_key,size=db.info.pop('review_row_base',(None,0))
        if base_key!=key:
            return
    else:
        size=entry[1]
    for pos in positions:
        size+=len(json.dumps(version.items[pos]['decision']))-len(json.dumps(old_rows[pos].get('decision')))
    db.info['review_row_snapshot']=((engine,version.id,version.revision),version.items,max(1,size))


@event.listens_for(SessionLocal,'after_commit')
def publish_review_rows(db):
    if not db.in_nested_transaction():
        db.info.pop('review_row_base',None)
        snapshot=db.info.pop('review_row_snapshot',None)
        if snapshot is not None:
            _cache.put(*snapshot)


@event.listens_for(SessionLocal,'after_rollback')
def discard_review_rows(db):
    db.info.pop('review_row_base',None)
    db.info.pop('review_row_snapshot',None)
