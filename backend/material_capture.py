"""Append row evidence to the same transaction as its business audit entry."""

import hashlib
import json
import zlib

from .models import MaterialEvent


def material_key(code):
    return hashlib.sha256(str(code).strip().casefold().encode()).hexdigest()


def handoff_snapshot(record):
    return json.loads(zlib.decompress(record.snapshot)) if record.snapshot else None


def _fields(row):
    fields = {}
    for name, value in row.items():
        # Return feedback is derived from already audited decisions, not a new edit.
        if name in ("id", "return_feedback"):
            continue
        if name in ("input", "result", "decision") and isinstance(value, dict) and value:
            fields.update((name + "." + key, item) for key, item in value.items())
        else:
            fields[name] = value
    return fields


def _delta(prior, current):
    old = _fields(prior) if prior else {}
    new = _fields(current) if current else {}
    before = {k: v for k, v in old.items() if k not in new or v != new[k]}
    after = {k: v for k, v in new.items() if k not in old or v != old[k]}
    return before, after


def _affected(before, after, include_unchanged):
    old = {row["id"]: row for row in before}
    for row in after:
        prior = old.pop(row["id"], None)
        if prior is None:
            yield row, "added", {}, _fields(row)
        elif row is not prior and row != prior:
            left, right = _delta(prior, row)
            yield row, "updated", left, right
        elif include_unchanged:
            yield row, "context", {}, {}
    for removed in old.values():
        yield removed, "removed", _fields(removed), {}


def record_lines(db, event, rows, before, after, include_unchanged):
    if rows is not None:
        changes = ((row, "context", {}, {}) for row in rows)
    else:
        changes = _affected(before or (), after or (), include_unchanged)
    # Use bounded executemany batches rather than putting thousands of rows in the audit JSON.
    db.flush([event])
    insert = MaterialEvent.__table__.insert()
    connection = db.connection()
    records = []
    for row, op, left, right in changes:
        code = str(row["input"]["material_code"])
        snapshot = None
        if event.action == "转交复审":
            snapshot = zlib.compress(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode(), 1)
        records.append(
            dict(
                audit_id=event.id,
                row_id=row["id"],
                batch_id=event.batch_id,
                version_id=event.version_id,
                material_key=material_key(code),
                code=code,
                name=str(row["input"].get("material_name") or ""),
                operation=op,
                before=left,
                after=right,
                snapshot=snapshot,
            )
        )
        if len(records) == 64:
            connection.execute(insert, records)
            records.clear()
    if records:
        connection.execute(insert, records)
