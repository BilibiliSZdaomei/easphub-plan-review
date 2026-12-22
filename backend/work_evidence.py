"""Line dimensions and verified business events for workload and review-time reports."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from . import plan_values, releases
from .db import MaterialEvent, Version
from .first_release import submission_outcome
from .governance import effective_input
from .part_volumes import material_key, volumes_as_of
from .transport import transport_quantities
from .table_query import with_material_matches
from .work_rounds import (
    OPEN,
    Round,
    RoundSource,
    authorized_rounds,
    review_operations,
    decision_groups,
)

APPROVALS = releases.APPROVED | {"APPROVAL_UNSPECIFIED"}


@dataclass(slots=True)
class Line:
    id: str
    code: str
    name: str
    local: str
    material: str
    tags: tuple
    sea: Decimal | None
    air: Decimal | None
    cm3: Decimal | None
    first_submission: bool = False
    submission_outcome: str = ""
    reference_missing: bool | None = None
    decision_note: str = ""


@dataclass(slots=True)
class Fact:
    kind: str
    rd: Round
    line: Line
    actor: str
    at: str
    status: str = ""
    note: str = ""
    event: str = ""
    actor_name: str = ""


def grade(value):
    return str(value or "").strip().upper()


@dataclass(frozen=True, slots=True)
class LineFields:
    tags: bool = True
    quantities: bool = True
    reference: bool = True


FULL_LINE = LineFields()
TIMING_LINE = LineFields(quantities=False, reference=False)


def material_tags(row, rule, fluids, key):
    result = with_material_matches(row, rule.package)["result"]
    hits = result.get("matched_keywords") or {}
    override = result.get("override")
    tags = {override} if override else {key for key, words in hits.items() if words}
    fluid_codes, fluid_words = fluids
    if (not override or override == "maintenance") and (
        key in fluid_codes
        or ("maintenance" in tags and fluid_words.intersection(hits.get("maintenance") or []))
    ):
        tags.add("fluids")
    return tuple(sorted(tags))


def material_line(row, rule, fluids, volumes=None, *, fields=FULL_LINE):
    item = effective_input(row)
    code = str(item.get("material_code") or "")
    key = material_key(code) if fields.tags or volumes else None
    tags = material_tags(row, rule, fluids, key) if fields.tags else ()
    match = volumes.get(key) if volumes else None
    sea, air = transport_quantities(item) if fields.quantities else (None, None)
    basis = row["result"].get("v4_basis") if fields.reference else None
    missing = None
    if basis is not None:
        from .v4 import amount

        p, v = amount(basis.get("fob_usd")), amount(basis.get("unit_cm3"))
        missing = p is None or p < 0 or v is None or v <= 0
    decision = row.get("decision") or {}
    return Line(
        row["id"],
        code,
        str(item.get("material_name") or ""),
        grade(item.get("local_abc")),
        grade(item.get("material_abc")),
        tags,
        sea,
        air,
        match[0] if match else None,
        reference_missing=missing,
        decision_note=str(decision.get("reason") or decision.get("reason_code") or "").strip()
        if volumes is not None
        else "",
    )


def collect_round(context: RoundSource, volumes, previous_codes, historical_notes, out, catalog=None):
    header, version, events = context.header, context.version, context.events
    rd, submitted, closed = context.rd, context.submitted, context.closed
    returned, returned_draft = context.returned, context.returned_draft
    released, assignee = context.released, context.assignee
    owner = rd.owner
    is_current = header.current_id == version.id
    source = {row["id"]: row for row in version.items}
    lines = {}
    for item_id, row in source.items():
        line = material_line(
            row, context.rule, context.fluids, volumes, fields=TIMING_LINE if out.efficiency else FULL_LINE
        )
        if catalog is not None:
            price, line.cm3 = plan_values.row_values(row, catalog)
            if line.reference_missing is not None:
                line.reference_missing = price is None or line.cm3 is None
        if submitted and not out.efficiency:
            line.first_submission = (material_key(line.code) or item_id) not in previous_codes
            line.submission_outcome = submission_outcome(
                version.state, header.batch_state, released, releases.status(row)
            )
        lines[item_id] = line
    include_reviews = out.s.role != "planner"
    operations = review_operations(events) if include_reviews or out.efficiency else ()
    if rd.phase == "IN_REVIEW":
        out.check_ready(rd, version, assignee, lines, events)
    if out.efficiency:
        out.efficiency.collect(rd, version, events, source, lines, submitted, closed, assignee, operations)
        return
    if not include_reviews:
        operations = ()
    signed = set()
    signed_notes = set()
    for ev in operations:
        for status, ids in decision_groups(ev).items():
            for key in ids:
                line = lines.get(key)
                if line is None:
                    continue
                signed.add((key, ev.user_id))
                note = str(
                    ev.detail.get("reason")
                    or ev.detail.get("reason_code")
                    or historical_notes.get((ev.id, key), "")
                    or ""
                )
                actor_name = ev.detail.get("actor_name") or ""
                out.add(
                    Fact("review", rd, line, ev.user_id, ev.created_at, status, note, ev.id, actor_name)
                )
                if note:
                    signed_notes.add((key, ev.user_id, note))
                    out.add(
                        Fact("note", rd, line, ev.user_id, ev.created_at, status, note, ev.id, actor_name)
                    )
    for item_id, line in lines.items():
        row = source[item_id]
        decision = row.get("decision") or {}
        status = decision.get("status", "")
        signer = decision.get("reviewer_id") or ""
        reviewed = decision.get("reviewed_at") or ""
        note = str(decision.get("reason") or decision.get("reason_code") or "")
        signer_name = decision.get("reviewer_name") or ""
        if returned_draft:
            previous = row.get("previous_decision") or {}
            if previous.get("status") in releases.APPROVED and not row.get("return_requested"):
                continue
            out.add(
                Fact(
                    "fix",
                    rd,
                    line,
                    owner,
                    version.created_at,
                    previous.get("status") or "",
                    row.get("return_reason") or previous.get("reason") or "",
                )
            )
            continue
        inherited = version.seq > 1 and (
            bool(reviewed and submitted and reviewed < submitted)
            or bool(row.get("previous_decision") and decision == row["previous_decision"])
        )
        if include_reviews and status and (item_id, signer) not in signed and not inherited:
            # A saved line can predate per-operation auditing. Never assign it to the final reviewer.
            out.add(Fact("review", rd, line, signer, reviewed, status, note, actor_name=signer_name))
        if (
            include_reviews
            and status
            and note
            and not inherited
            and (item_id, signer, note) not in signed_notes
        ):
            out.add(Fact("legacy_note", rd, line, signer, reviewed, status, note, actor_name=signer_name))
        release_line = released and status in releases.APPROVED
        if submitted:
            kind = "first" if line.first_submission else "resubmitted"
            out.add(Fact(kind, rd, line, owner, submitted, line.submission_outcome, note))
        if release_line:
            out.add(Fact("released", rd, line, signer, closed, status, note, actor_name=signer_name))
        if version.state == "RETURNED" or (version.state == releases.SPLIT and not release_line):
            out.add(
                Fact(
                    "returned",
                    rd,
                    line,
                    returned.user_id if returned else "",
                    closed,
                    status,
                    note or (returned.detail.get("reason", "") if returned else ""),
                    actor_name=returned.detail.get("actor_name", "") if returned else "",
                )
            )
        if is_current and header.batch_state in OPEN and not status:
            out.add(Fact("pending", rd, line, assignee, submitted))
    for ev in events:
        if ev.action == "转交复审":
            out.handoff(rd, ev, lines)


def read_evidence(db, user, selection, out):
    last_batch = None
    previous_codes = set()
    last_seq = 0
    planner_only = selection.role == "planner" and not out.efficiency
    for chunk in authorized_rounds(db, user, selection, planner_only=planner_only):
        historical_notes = {}
        if selection.role != "planner" and not out.efficiency:
            legacy_saves = [
                ev.id
                for ctx in chunk
                for ev in ctx.events
                if ev.action == "保存行复审"
                and not ev.detail.get("reason")
                and "reason_code" not in ev.detail
            ]
            category = MaterialEvent.after["decision.reason_code"].as_string()
            for pos in range(0, len(legacy_saves), 400):
                saved = select(MaterialEvent.audit_id, MaterialEvent.row_id, category).where(
                    MaterialEvent.audit_id.in_(legacy_saves[pos : pos + 400]), category != ""
                )
                historical_notes.update(
                    ((audit_id, row_id), v) for audit_id, row_id, v in db.execute(saved)
                )
        lookups = {}
        template = not out.efficiency and plan_values.template_volumes()
        if not out.efficiency and not template:
            days = defaultdict(set)
            for ctx in chunk:
                v = ctx.version
                day = (ctx.submitted or v.finalized_at or v.created_at)[:10]
                days[day].update(row["input"].get("material_code") for row in v.items)
            lookups = {
                day: volumes_as_of(db, codes, date.fromisoformat(day)) for day, codes in days.items()
            }
        for ctx in chunk:
            h, v = ctx.header, ctx.version
            if last_batch != h.batch_id:
                previous_codes.clear()
                last_batch, last_seq = h.batch_id, 0
            # A date or reviewer filter can skip the earlier submission of the same material.
            if not out.efficiency and v.seq > last_seq + 1 and v.state != "DRAFT":
                prior = (
                    select(Version.items)
                    .where(
                        Version.batch_id == h.batch_id,
                        Version.seq > last_seq,
                        Version.seq < v.seq,
                        Version.state != "DRAFT",
                    )
                    .order_by(Version.seq)
                )
                for earlier in db.scalars(prior.execution_options(yield_per=1)):
                    previous_codes.update(
                        material_key(row["input"].get("material_code")) or row["id"] for row in earlier
                    )
            volumes = None if out.efficiency else lookups.get((ctx.submitted or v.finalized_at or v.created_at)[:10], {})
            catalog = plan_values.reference(db, ctx.rule.package.get("v4_source")) if template else None
            collect_round(ctx, volumes, previous_codes, historical_notes, out, catalog)
            if not out.efficiency and v.state != "DRAFT":
                previous_codes.update(
                    material_key(row["input"].get("material_code")) or row["id"] for row in v.items
                )
                last_seq = v.seq
