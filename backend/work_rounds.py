"""The common authorization, snapshot and history boundary for work reports."""

from collections import defaultdict
from dataclasses import dataclass
from types import SimpleNamespace

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import defer

from . import releases
from .db import Audit, Batch, Rule, RuleCatalog, User, Version, Warehouse
from .markets import market_key
from .material_words import description_matcher
from .part_volumes import material_key
from .periods import period_info
from .plan_visibility import recorded_decision, visible_batch_filter
from .review_recipients import eligible_reviewer
from .version_rows import hydrate_read_rows

ACTIONS = ("提交复审", "保存行复审", "取消复审", "完成终审", "退回修改", "转交复审", "撤销明细操作", "重做明细操作")
OPEN = ("SUBMITTED", "IN_REVIEW")
FINISHED = ("APPROVED", "REJECTED", "RETURNED", releases.SPLIT)


@dataclass(slots=True)
class Round:
    batch: str
    title: str
    number: str
    market: str
    warehouse: str
    period: str
    period_day: str
    owner: str
    version: str
    seq: int
    as_of: str
    rule_id: str = ""
    standard: str = ""
    size: int = 0
    phase: str = ""
    phase_since: str = ""
    price_limits: tuple = ()


def fluid_keys(db, rule):
    sheet = db.get(RuleCatalog, (rule.id, "fluids"))
    if not sheet:
        return set(), set()
    codes = set()
    words = set()
    matcher = description_matcher(rule.package.get("keywords", {}).get("maintenance", []))
    for entry in sheet.rows:
        source = entry["values"]
        code = material_key(source.get("SKU"))
        if code:
            codes.add(code)
        words.update(matcher(str(source.get("物料描述") or "")))
    return codes, words


def review_operations(events):
    """Count effective saves once, restoring their original author and time after redo."""
    active = []
    undo, redo = [], []
    for event in events:
        detail = event.detail
        if event.action in ("保存行复审", "取消复审"):
            active.append([event, True])
            undo.append(len(active) - 1)
            redo.clear()
        elif event.action == "完成终审":
            active.append([event, True])
        elif event.action == "转交复审":
            undo.clear()
            redo.clear()
        elif detail.get("operation") in ("复审决定", "取消复审"):
            if event.action == "撤销明细操作" and undo:
                index = undo.pop()
                active[index][1] = False
                redo.append(index)
            elif event.action == "重做明细操作" and redo:
                index = redo.pop()
                active[index][1] = True
                undo.append(index)
    # A reset can affect part of a bulk save. Keep later decisions, and never
    # rewrite the audit event or count a reset as another reviewed line.
    effective, reopened = [], set()
    for event, enabled in reversed(active):
        if not enabled:
            continue
        if event.action == "取消复审":
            reopened.update(event.detail["ids"])
            continue
        if reopened and event.action == "保存行复审" and not reopened.isdisjoint(event.detail.get("ids", [])):
            groups = {
                status: [rid for rid in ids if rid not in reopened]
                for status, ids in decision_groups(event).items()
            }
            groups = {status: ids for status, ids in groups.items() if ids}
            if not groups:
                continue
            event = SimpleNamespace(
                id=event.id, user_id=event.user_id, created_at=event.created_at, action=event.action,
                detail={**event.detail, "line_statuses": groups},
            )
        effective.append(event)
    effective.reverse()
    return effective


def decision_groups(event):
    d = event.detail
    if d.get("line_statuses"):
        return d["line_statuses"]
    if event.action != "保存行复审" or not d.get("ids"):
        return {}
    status = d.get("decision") or "UNKNOWN"
    if status == "APPROVED" and d.get("exception_approved") != 0:
        status = (
            "EXCEPTION_APPROVED" if d.get("exception_approved") == len(d["ids"]) else "APPROVAL_UNSPECIFIED"
        )
    return {status: d["ids"]}


@dataclass(slots=True)
class RoundSource:
    header: object
    version: Version
    events: list[Audit]
    rule: Rule
    fluids: tuple[set, set]
    assignee: str
    rd: Round
    submitted: str
    closed: str
    returned: Audit | None
    returned_draft: bool
    released: bool


def round_source(header, events, rule, fluids, assignee) -> RoundSource | None:
    version = header.Version
    submit = next((e for e in events if e.action == "提交复审"), None)
    returned = next((e for e in events if e.action == "退回修改"), None)
    finalized = next((e for e in events if e.action == "完成终审"), None)
    submitted = version.submitted_at or (submit.created_at if submit else "")
    is_current = header.current_id == version.id
    returned_draft = is_current and header.batch_state == "RETURNED" and version.state == "DRAFT"
    if not submitted and not returned_draft and version.state == "DRAFT":
        return
    owner = submit.user_id if submit else header.owner
    closed = version.finalized_at or (
        returned.created_at if returned else finalized.created_at if finalized else ""
    )
    rd = Round(
        header.batch_id,
        header.title,
        header.number,
        market_key(header.market),
        header.warehouse,
        header.period,
        period_info(header.period, strict=False)["start"] or "",
        owner,
        version.id,
        version.seq,
        (submitted or closed or version.created_at)[:10],
    )
    rd.rule_id, rd.standard, rd.size = rule.id, rule.name, len(version.items)
    params = rule.package.get("params", {})
    rd.price_limits = (params.get("medium_price_usd"), params.get("high_price_usd"))
    if is_current:
        rd.phase = header.batch_state
        rd.phase_since = (
            version.created_at
            if returned_draft
            else submitted
            if header.batch_state == "SUBMITTED"
            else next((e.created_at for e in events if e.action == "领取复审"), "")
        )
    released = releases.round_can_release(version, header.current_id)
    return RoundSource(
        header,
        version,
        events,
        rule,
        fluids,
        assignee,
        rd,
        submitted,
        closed,
        returned,
        returned_draft,
        released,
    )


def round_chunks(headers, *, max_versions=12, max_rows=10000):
    """Keep large versions separate without splitting their audit history."""
    chunk = []
    rows = 0
    for header in headers:
        counts = header.Version.row_counts
        size = counts.get("total", max_rows) if counts else max_rows
        if chunk and (rows + size > max_rows or len(chunk) >= max_versions):
            yield chunk
            rows, chunk = 0, []
        chunk.append(header)
        rows += size
    if chunk:
        yield chunk


def selected_headers(db, user, selection, *, analysis):
    # Filter authorized round headers before loading large item payloads; no scan of article JSON per keystroke.
    query = (
        select(
            Version,
            Batch.id.label("batch_id"),
            Batch.current_id,
            Batch.state.label("batch_state"),
            Batch.title,
            Batch.number,
            Batch.warehouse,
            Batch.period,
            Batch.owner,
            Batch.updated_at,
            Warehouse.market,
        )
        .join(Batch, Version.batch_id == Batch.id)
        .join(Warehouse, Batch.warehouse == Warehouse.code)
        .options(defer(Version.items))
        .where(
            or_(Version.state != "DRAFT", and_(Batch.current_id == Version.id, Batch.state == "RETURNED")),
            visible_batch_filter(db, user),
        )
        .order_by(Version.batch_id, Version.seq)
    )
    if selection.warehouse:
        query = query.where(Batch.warehouse == selection.warehouse)
    if analysis:
        query = query.where(Version.state.in_((*OPEN, *FINISHED)))
    if selection.role == "planner" and selection.person:
        query = query.where(Batch.owner == selection.person)
    elif selection.person:
        person = selection.person
        involvement = (
            select(1)
            .where(
                Audit.batch_id == Version.batch_id,
                Audit.version_id == Version.id,
                Audit.action.in_(ACTIONS),
                or_(
                    Audit.user_id == person,
                    and_(Audit.action == "转交复审", Audit.detail["reviewer_id"].as_string() == person),
                ),
            )
            .correlate(Version)
            .exists()
        )
        reviewed = or_(Version.reviewer_id == person, involvement, recorded_decision(db, person))
        query = query.where(
            or_(Batch.owner == person, reviewed) if selection.role == "combined" else reviewed
        )
    for h in db.execute(query):
        if selection.market and market_key(h.market) != selection.market:
            continue
        v = h.Version
        if (
            analysis
            and selection.clock == "activity"
            and v.submitted_at
            and not selection.in_range(v.submitted_at)
        ):
            continue
        if selection.clock == "plan":
            if not selection.in_range(period_info(h.period, strict=False)["start"]):
                continue
        elif not (h.current_id == v.id and h.batch_state in (*OPEN, "RETURNED")):
            # Older records may only have a batch update time. Include their full activity envelope.
            if (v.created_at or "")[:10] > selection.end or max(
                h.updated_at or "", v.finalized_at or "", v.submitted_at or ""
            )[:10] < selection.start:
                continue
        yield h


def authorized_rounds(db, user, selection, *, analysis=False, planner_only=False, need_tags=True):
    """Yield authorized chunks from one database snapshot, in submission order."""
    candidates = selected_headers(db, user, selection, analysis=analysis)
    rule_cache = {}
    actions = (
        (*ACTIONS, "领取复审")
        if not planner_only
        else ("提交复审", "退回修改", "完成终审", "领取复审", "撤销明细操作", "重做明细操作")
    )
    for chunk in round_chunks(candidates):
        versions = [h.Version for h in chunk]
        ids = [v.id for v in versions]
        hydrate_read_rows(db, versions)
        assigned = {v.reviewer_id for v in versions if v.state in OPEN and v.reviewer_id}
        need_assignee = not analysis or selection.person
        reviewers = (
            {u.id: u for u in db.scalars(select(User).where(User.id.in_(assigned)))}
            if assigned and need_assignee
            else {}
        )
        history = defaultdict(list)
        batch_ids = {h.batch_id for h in chunk}
        for e in db.scalars(
            select(Audit)
            .where(Audit.batch_id.in_(batch_ids), Audit.version_id.in_(ids), Audit.action.in_(actions))
            .order_by(Audit.created_at, Audit.id)
        ):
            history[e.version_id].append(e)
        contexts = []
        for h in chunk:
            v = h.Version
            if v.rule_id not in rule_cache:
                rule = db.get(Rule, v.rule_id)
                rule_cache[v.rule_id] = (rule, fluid_keys(db, rule) if need_tags else (set(), set()))
            rule, fluids = rule_cache[v.rule_id]
            assignee = v.reviewer_id if eligible_reviewer(reviewers.get(v.reviewer_id), h) else ""
            context = round_source(h, history[v.id], rule, fluids, assignee)
            if context:
                contexts.append(context)
        if contexts:
            yield contexts
        for v in versions:
            db.expire(v, ["items"])
