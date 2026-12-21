"""Read-only return feedback. It is never a review decision or a quantity instruction."""

from sqlalchemy import select

from .db import Version
from .rules import REASON_LABELS


def note(decision):
    """A reason category by itself is meaningful, even without free text."""
    if not decision:
        return None
    code = decision.get("reason_code")
    return (decision.get("reason") or "").strip() or REASON_LABELS.get(code, code) or None


def review_note(row):
    # A new decision, including an approval without a note, ends the fallback.
    if row.get("decision"):
        return note(row["decision"])
    return row.get("return_reason") or note(row.get("return_feedback"))


def _continues(decision):
    return not decision or (decision.get("status") in ("REJECTED", "RETURNED") and not note(decision))


def next_feedback(row, seq):
    """Freeze the last rejection and its actual author when creating a child version."""
    decision = row.get("decision")
    if _continues(decision):
        return row.get("return_feedback")
    if decision.get("status") not in ("REJECTED", "RETURNED"):
        return None
    return {
        "seq": seq,
        "row_id": row["id"],
        **{key: decision.get(key) for key in
           ("status", "reason", "reason_code", "reviewer_id", "reviewer_name", "reviewed_at")},
    }


def history_label(feedback):
    if not feedback:
        return ""
    return " · ".join(filter(None, (f"V{feedback['seq']}", feedback.get("reviewer_name"))))


def row_key(row):
    return row["id"], row["input"]["material_code"].casefold()


def resolve_legacy(db, version, rows):
    """Reconstruct only missing snapshots from contiguous frozen ancestors.

    One batched lookup per generation, independent of the number of materials.
    Explicit null is a boundary. Do not rely on an unversioned previous_decision
    (some older installations copied those across several return rounds).
    """
    wanted = {row_key(row) for row in rows if "return_feedback" not in row}
    found = {}
    for seq in range(version.seq - 1, 0, -1):
        if not wanted:
            break
        prior = db.scalar(select(Version.items).where(
            Version.batch_id == version.batch_id, Version.seq == seq,
            Version.state.in_(("RETURNED", "RELEASED_WITH_RETURNS")),
        ))
        if not prior:
            break
        remaining = set()
        for row in prior:
            key = row_key(row)
            if key not in wanted:
                continue
            if not _continues(row.get("decision")) or "return_feedback" in row:
                feedback = next_feedback(row, seq)
                if feedback:
                    found[key] = feedback
            else:
                remaining.add(key)
        wanted = remaining
    return found


def project_rows(db, version, rows, *, snapshot=None):
    """Keep saved drafts, optimistic locks, undo records and cached raw rows untouched."""
    if version.seq < 2:
        return rows
    if not any("return_feedback" not in row for row in rows):
        return rows
    if snapshot is None:
        found = resolve_legacy(db, version, rows)
    else:
        # This memo belongs to one committed version and revision. Never cache a session.
        found = snapshot.project(lambda items: resolve_legacy(db, version, items), key=resolve_legacy)
    return [
        row if "return_feedback" in row else {**row, "return_feedback": found.get(row_key(row))}
        for row in rows
    ]
