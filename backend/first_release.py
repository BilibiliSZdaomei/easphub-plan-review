"""First-submission quality for closed plans, using the work-record outcome rules."""
from collections import OrderedDict
from itertools import groupby
from threading import Lock

from sqlalchemy import select

from . import releases
from .db import Audit, Version
from .governance import effective_input
from .part_volumes import material_key
from .work_rounds import FINISHED, OPEN

# Finalized plans are immutable. Keep only their two small totals between queue polls.
_cache = OrderedDict()
_lock = Lock()


def submission_outcome(state, batch_state, released, status):
    if released and status in releases.APPROVED:
        return status
    if state in FINISHED and not (state == "APPROVED" and not released):
        return "NOT_RELEASED"
    if state in OPEN and batch_state != "VOID":
        return "AWAITING"
    return "UNKNOWN"


def _tally(batch, versions):
    previous = set()
    released = known = 0
    for v in versions:
        allowed = releases.round_can_release(v, batch["current_id"])
        codes = set()
        for row in v.items:
            key = material_key(effective_input(row).get("material_code")) or row["id"]
            codes.add(key)
            if key in previous or not (v.submitted_at or v.has_submission):
                continue
            outcome = submission_outcome(v.state, batch["state"], allowed, releases.status(row))
            if outcome in releases.APPROVED:
                released += 1
                known += 1
            elif outcome == "NOT_RELEASED":
                known += 1
        previous.update(codes)
    return {"released": released, "known": known}


def add_first_release(db, rows):
    """Use queue headers for single-round plans. Stream uncached revisions in batch order."""
    missing = {}
    for b in rows:
        if b["state"] not in ("APPROVED", "REJECTED", "PARTIALLY_APPROVED"):
            continue
        counts = b["summary"]
        if b["version"] == 1 and b.get("_submitted"):
            total = counts["total"]
            approved = counts.get("review_approved", 0) + counts.get("review_exception", 0)
            if b["state"] == "APPROVED" and approved == total:
                b["first_release"] = {"released": total, "known": total}
                continue
            if b["state"] == "REJECTED":
                b["first_release"] = {"released": 0, "known": total}
                continue
        key = (db.get_bind(), b["id"], b["current_id"], b["revision"], b["state"])
        with _lock:
            result = _cache.get(key)
        if result is None:
            missing[b["id"]] = (key, b)
        else:
            b["first_release"] = result.copy()

    ids = list(missing)
    submitted = select(Audit.id).where(Audit.batch_id == Version.batch_id, Audit.version_id == Version.id,
                                      Audit.action == "提交复审").exists()
    for start in range(0, len(ids), 200):
        query = (select(Version.batch_id, Version.id, Version.state, Version.submitted_at,
                        submitted.label("has_submission"), Version.items)
                 .where(Version.batch_id.in_(ids[start:start + 200]), Version.state != "DRAFT")
                 .order_by(Version.batch_id, Version.seq).execution_options(yield_per=1))
        for batch_id, versions in groupby(db.execute(query), key=lambda v: v.batch_id):
            key, batch = missing[batch_id]
            result = _tally(batch, versions)
            batch["first_release"] = result.copy()
            with _lock:
                _cache[key] = result
                if len(_cache) > 4096:
                    _cache.popitem(last=False)
