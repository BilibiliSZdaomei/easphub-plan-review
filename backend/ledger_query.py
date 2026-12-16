"""Version-scoped review progress and immutable handoff records."""

from collections import Counter, defaultdict

from fastapi import HTTPException
from sqlalchemy import select

from .db import Audit, Version

STATUS = {
    "PENDING": ("待复审", "Pending"),
    "APPROVED": ("批准", "Approved"),
    "BATCH_APPROVED": ("整批通过", "Batch approved"),
    "EXCEPTION_APPROVED": ("例外批准", "Exception approved"),
    "REJECTED": ("不批准", "Rejected"),
    "RETURNED": ("退回修改", "Changes requested"),
    "APPROVAL_UNSPECIFIED": ("批准（旧记录未区分例外）", "Approved (type not recorded)"),
}
ACTIONS = {
    "放行备料": "Released for ordering",
    "保存行复审": "Row review",
    "取消复审": "Reopen for review",
    "领取复审": "Claim",
    "转交复审": "Handoff",
    "撤销明细操作": "Undo",
    "重做明细操作": "Redo",
    "完成终审": "Final decision",
    "退回修改": "Return plan",
}


def at_handoff(at, event_id, frozen):
    # UUIDs identify events but are not a clock. Peers at a legacy handoff's exact
    # timestamp cannot be attributed to either side of the boundary.
    return (at < frozen.created_at) | ((at == frozen.created_at) & (event_id == frozen.id))


def has_tied_events(db, batch, version, frozen):
    if not frozen:
        return False
    return (
        db.scalar(
            select(Audit.id)
            .join(Version, Version.id == Audit.version_id)
            .where(
                Audit.batch_id == batch.id,
                Version.batch_id == batch.id,
                Version.seq <= version.seq,
                Audit.created_at == frozen.created_at,
                Audit.id != frozen.id,
            )
            .limit(1)
        )
        is not None
    )


def progress(items):
    counts = Counter((row.get("decision") or {}).get("status") or "PENDING" for row in items)
    return {
        "total": len(items),
        "reviewed": len(items) - counts["PENDING"],
        "pending": counts["PENDING"],
        "approved": counts["APPROVED"] + counts["BATCH_APPROVED"],
        "exception": counts["EXCEPTION_APPROVED"],
        "rejected": counts["REJECTED"],
        "returned": counts["RETURNED"],
    }


def capture_handoff(items):
    # Notes shared by a batch operation are stored once.
    notes = {}
    signed = {}
    for row in items:
        d = row.get("decision") or {}
        if d.get("status"):
            note = d.get("reason") or ""
            signed[row["id"]] = [
                d["status"],
                d.get("reviewer_name"),
                d.get("reviewed_at"),
                notes.setdefault(note, len(notes)),
                d.get("reviewer_id"),
            ]
    return {"progress": progress(items), "handoff_rows": signed, "handoff_notes": list(notes)}


def status_groups(items, ids):
    groups = defaultdict(list)
    wanted = set(ids)
    for r in items:
        if r["id"] in wanted:
            groups[(r.get("decision") or {}).get("status") or "PENDING"].append(r["id"])
    return dict(groups)


def transfers(db, batch, version, latest=False):
    details = Audit.detail
    query = (
        select(
            Audit.id,
            Audit.created_at,
            details["from_reviewer_name"].as_string(),
            details["reviewer_name"].as_string(),
            details["progress"],
        )
        .where(Audit.batch_id == batch.id, Audit.version_id == version.id, Audit.action == "转交复审")
        .order_by(Audit.created_at.desc(), Audit.id.desc())
    )
    return [
        {"id": id_, "at": at, "sender": sender, "recipient": recipient, "progress": counts}
        for id_, at, sender, recipient, counts in db.execute(query.limit(1) if latest else query)
    ]


def lines(db, batch, version, handoff=""):
    frozen = None
    if handoff:
        frozen = db.scalar(
            select(Audit).where(
                Audit.id == handoff,
                Audit.batch_id == batch.id,
                Audit.version_id == version.id,
                Audit.action == "转交复审",
            )
        )
        if frozen is None:
            raise HTTPException(404, "本版本没有这次转交记录")
        if "handoff_rows" not in frozen.detail:
            raise HTTPException(409, "此次转交未保存当时的逐行状态")
    rows = []
    source_rows = version.items
    if frozen and frozen.detail.get("material_trace"):
        from .db import MaterialEvent
        from .material_capture import handoff_snapshot

        records = db.scalars(
            select(MaterialEvent)
            .where(MaterialEvent.audit_id == frozen.id)
            .order_by(MaterialEvent.code, MaterialEvent.row_id)
            .execution_options(yield_per=128)
        )
        source_rows = (handoff_snapshot(record) for record in records)
    for row in source_rows:
        source = row["input"]
        if frozen:
            stored = frozen.detail["handoff_rows"].get(row["id"])
            status, reviewer, at, note = (
                (stored[0], stored[1], stored[2], frozen.detail["handoff_notes"][stored[3]])
                if stored
                else ("PENDING", None, None, None)
            )
            signer = stored[4] if stored and len(stored) > 4 else None
        else:
            d = row.get("decision") or {}
            status, reviewer, at, note = (
                d.get("status") or "PENDING",
                d.get("reviewer_name"),
                d.get("reviewed_at"),
                d.get("reason"),
            )
            signer = d.get("reviewer_id")
        rows.append(
            {
                "id": row["id"],
                "code": source["material_code"],
                "name": source.get("material_name"),
                "status": status,
                "reviewer": reviewer,
                "reviewer_id": signer,
                "at": at,
                "note": note,
            }
        )
    return rows, frozen.detail["progress"] if frozen else progress(version.items), frozen


def reviewer_totals(rows):
    counts = {}
    for row in rows:
        if row["status"] == "PENDING":
            continue
        key = row["reviewer_id"] or row["reviewer"] or ""
        group = counts.setdefault(
            key,
            {
                "id": key,
                "name": row["reviewer"],
                "reviewed": 0,
                "APPROVED": 0,
                "EXCEPTION_APPROVED": 0,
                "REJECTED": 0,
                "RETURNED": 0,
            },
        )
        group["reviewed"] += 1
        status = "APPROVED" if row["status"] == "BATCH_APPROVED" else row["status"]
        group[status] = group.get(status, 0) + 1
    return sorted(counts.values(), key=lambda g: (-g["reviewed"], g["name"] or "", g["id"]))


def list_page(db, batch, version, handoff, q, status, page):
    rows, counts, frozen = lines(db, batch, version, handoff)
    reviewers = reviewer_totals(rows)
    if status and status not in STATUS:
        raise HTTPException(422, "无效的复审状态")
    needle = q.strip().casefold()
    rows = [
        r
        for r in rows
        if (not status or r["status"] == status or status == "APPROVED" and r["status"] == "BATCH_APPROVED")
        and (not needle or any(needle in (r[k] or "").casefold() for k in ("code", "name", "reviewer")))
    ]
    size = 25
    page = min(max(page, 1), max(1, (len(rows) + size - 1) // size))
    history = transfers(db, batch, version)
    if frozen:
        history = [item for item in history if at_handoff(item["at"], item["id"], frozen)]
    return {
        "items": rows[(page - 1) * size : page * size],
        "total": len(rows),
        "page": page,
        "page_size": size,
        "progress": counts,
        "transfers": history,
        "reviewers": reviewers,
        "ambiguous_handoff": has_tied_events(db, batch, version, frozen),
    }
