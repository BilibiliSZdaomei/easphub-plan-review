"""Report closed first submissions even while the next review round is open."""
from collections import OrderedDict
from itertools import groupby
from threading import Lock

from sqlalchemy import select

from . import releases
from .db import Audit, Version
from .governance import effective_input
from .part_volumes import material_key
from .work_rounds import FINISHED, OPEN

# Only completed rounds contribute. Editing or resubmitting a returned draft
# doesn't change those outcomes.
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


def _remember(entry, result):
    key, batch = entry
    batch["first_release"] = result.copy()
    with _lock:
        _cache[key] = result
        if len(_cache) > 4096:
            _cache.popitem(last=False)


def _after_first_return(db, missing):
    # V2 may contain just a handful of returned lines. Its denominator must
    # come from the frozen V1, never the current draft or review progress.
    ids = [bid for bid, (_, b) in missing.items() if b["version"] == 2 and b["state"] in ("RETURNED", *OPEN)]
    for start in range(0, len(ids), 200):
        query = select(Version.batch_id, Version.state, Version.row_counts).where(
            Version.batch_id.in_(ids[start:start + 200]), Version.seq == 1,
            Version.submitted_at.is_not(None), Version.state.in_(("RETURNED", releases.SPLIT)),
        )
        for bid, state, counts in db.execute(query):
            if not counts or not counts.get("total"):
                continue
            approved = counts.get("review_approved", 0) + counts.get("review_exception", 0)
            if state == releases.SPLIT and not approved:
                continue  # Older summaries may not have approval counts.
            _remember(missing.pop(bid), {"released": approved if state == releases.SPLIT else 0,
                                         "known": counts["total"]})


def add_first_release(db, rows):
    """Prefer queue and V1 headers. Later rounds need per-material deduplication."""
    missing = {}
    for b in rows:
        ongoing = b["state"] in ("RETURNED", *OPEN) and b["version"] > 1
        if not ongoing and b["state"] not in ("APPROVED", "REJECTED", "PARTIALLY_APPROVED"):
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
        outcome = None if ongoing else (b["revision"], b["state"])
        key = (db.get_bind(), b["id"], b["current_id"], outcome)
        with _lock:
            result = _cache.get(key)
        if result is None:
            missing[b["id"]] = (key, b)
        else:
            b["first_release"] = result.copy()

    _after_first_return(db, missing)
    ids = list(missing)
    submitted = select(Audit.id).where(Audit.batch_id == Version.batch_id, Audit.version_id == Version.id,
                                      Audit.action == "提交复审").exists()
    for start in range(0, len(ids), 200):
        query = (select(Version.batch_id, Version.id, Version.state, Version.submitted_at,
                        submitted.label("has_submission"), Version.items)
                 .where(Version.batch_id.in_(ids[start:start + 200]),
                        Version.state.in_((*FINISHED, "PARTIALLY_APPROVED")))
                 .order_by(Version.batch_id, Version.seq).execution_options(yield_per=1))
        for batch_id, versions in groupby(db.execute(query), key=lambda v: v.batch_id):
            entry = missing[batch_id]
            _remember(entry, _tally(entry[1], versions))
