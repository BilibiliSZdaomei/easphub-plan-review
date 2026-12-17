"""Material history within one authorized plan, bounded by version and optional handoff."""

from itertools import islice

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select, true

from . import ledger_query as review_ledger
from .audit_identity import action_role, actor_display, actor_name
from .db import Audit, MaterialEvent, User, Version
from .material_capture import material_key
from .table_query import COLUMNS

FIELD_NAMES = {key: label for key, label, _ in COLUMNS}
FIELD_NAMES.update(
    reason_code="原因类别",
    reviewer_name="复审员",
    reviewer_id="复审员账号标识",
    reviewed_at="复审时间",
    return_requested="需修改",
    return_reason="退回原因",
    monthly_sales="历史月销量",
    source="来源",
    source_values="原表值",
    source_formulas="原表公式",
    data_status="资料状态",
    manual_flags="人工关注",
    previous_decision="上版复审决定",
    adjustment="调整记录",
    submission_override="提交确认",
    rule_id="审核标准",
    snapshot_id="数据快照",
)
PREFIX_NAMES = {
    "decision": "复审",
    "previous_decision": "上版复审",
    "result": "计算",
    "adjustment": "调整",
    "submission_override": "提交确认",
    "basis": "依据",
    "effective": "主数据生效值",
}
PAGE_SIZE = 25
PLAN_STEPS = {
    "新建计划",
    "复制为新计划",
    "提交复审",
    "领取复审",
    "转交复审",
    "完成终审",
    "退回修改",
    "作废计划",
    "切换计算依据",
}
LINE_COLUMNS = (
    MaterialEvent.row_id,
    MaterialEvent.code,
    MaterialEvent.name,
    MaterialEvent.operation,
    MaterialEvent.before,
    MaterialEvent.after,
)


def field_label(path):
    section, _, key = path.partition(".")
    if not key:
        return FIELD_NAMES.get(section, section)
    title = FIELD_NAMES.get(key, key)
    if section in ("decision", "previous_decision"):
        title = {"status": "决定", "reason": "备注"}.get(key, title)
    return PREFIX_NAMES[section] + " · " + title if section in PREFIX_NAMES else title


def handoff_event(db, batch, version, handoff):
    if not handoff:
        return None
    event = db.scalar(
        select(Audit).where(
            Audit.id == handoff,
            Audit.batch_id == batch.id,
            Audit.version_id == version.id,
            Audit.action == "转交复审",
        )
    )
    if event is None:
        raise HTTPException(404, "本版本没有这次转交记录")
    return event


def _within(at, key, until):
    stamp, boundary_id = until[:2]
    on_boundary = key == boundary_id if until[2:] == ("handoff",) else key <= boundary_id
    return (at < stamp) | ((at == stamp) & on_boundary)


def _events(db, batch, version, until, reverse, event_id, single_counts, key_filter):
    query = (
        select(Audit, User.name, Version.seq)
        .join(Version, Version.id == Audit.version_id)
        .outerjoin(User, User.id == Audit.user_id)
        .where(Audit.batch_id == batch.id, Version.batch_id == batch.id, Version.seq <= version.seq)
    )
    if until:
        query = query.where(_within(Audit.created_at, Audit.id, until))
    if event_id:
        query = query.where(Audit.id == event_id)
    columns = (Audit.created_at, Audit.id)
    order = [c.desc() if reverse else c.asc() for c in columns]
    cursor = None
    while True:
        limited = query
        if cursor:
            at, key = cursor
            after = (
                (Audit.created_at < at) | ((Audit.created_at == at) & (Audit.id < key))
                if reverse
                else (Audit.created_at > at) | ((Audit.created_at == at) & (Audit.id > key))
            )
            limited = limited.where(after)
        chunk = db.execute(limited.order_by(*order).limit(32)).all()
        if not chunk:
            return
        # On a complete export retrieve single-line signatures in the same batches as their
        # audit entries. A paged UI instead loads only the few rows actually displayed.
        single_ids = [audit.id for audit, _, _ in chunk if single_counts.get(audit.id, (0, 0))[0] == 1]
        single_rows = {}
        if single_ids:
            evidence = select(MaterialEvent.audit_id, *LINE_COLUMNS).where(
                MaterialEvent.audit_id.in_(single_ids), key_filter
            )
            single_rows = {row.audit_id: row for row in db.execute(evidence)}
        for audit, actor, seq in chunk:
            yield audit, actor, seq, single_rows.get(audit.id)
        if len(chunk) < 32:
            return
        last = chunk[-1][0]
        cursor = (last.created_at, last.id)


def _change(key, old, new, before_known=True, after_known=True):
    return {
        "field": key,
        "label": field_label(key),
        "before": old,
        "after": new,
        "before_known": before_known,
        "after_known": after_known,
    }


def _base(event, actor, seq):
    d = event.detail
    name = actor_name(event.action, d, actor)
    role = action_role(event.action, d)
    recipient = d.get("reviewer_name", "") if event.action == "转交复审" else ""
    changes = []
    if event.action == "切换计算依据":
        for field, old, new in (
            ("rule_id", "old_rule", "new_rule"),
            ("snapshot_id", "old_snapshot", "new_snapshot"),
        ):
            if old in d and new in d and d[old] != d[new]:
                changes.append(_change(field, d[old], d[new]))
    if event.action == "退回修改" and d.get("new_version"):
        changes.append(_change("draft_version_id", event.version_id, d["new_version"]))
    return {
        "event_id": event.id,
        "version_no": seq,
        "at": event.created_at,
        "action": event.action,
        "actor": name,
        "actor_role": role,
        "actor_display": actor_display(name, role),
        "actor_id": event.user_id,
        "scope": "plan",
        "material_code": "",
        "material_name": "",
        "row_id": "",
        "operation": d.get("operation", ""),
        "source_operation": d.get("operation", ""),
        "changes": changes,
        "status": "",
        "outcome": d.get("outcome", "") if event.action == "完成终审" else "",
        **(
            {"filtered": d["filtered"]}
            if event.action in ("创建导出", "下载文件") and isinstance(d.get("filtered"), bool)
            else {}
        ),
        "recipient": recipient,
        **({"recipient_display": actor_display(recipient, "REVIEWER")} if recipient else {}),
        "note": d.get("reason", ""),
        "legacy": not bool(d.get("material_trace")),
    }


def _material(base, row_id, code="", name="", **extra):
    return {
        **base,
        "scope": "material",
        "material_code": code or "",
        "material_name": name or "",
        "row_id": row_id,
        **extra,
    }


def _new_item(base, row, audit_detail, statuses):
    old, new = row.before or {}, row.after or {}
    changes = [
        *base["changes"],
        *(_change(key, old.get(key), new.get(key)) for key in sorted(old.keys() | new.keys())),
    ]
    status = new.get("decision.status") or statuses.get(row.row_id, "")
    note = base["note"] or new.get("decision.reason") or new.get("return_reason") or ""
    if base["action"] == "转交复审" and "handoff_rows" in audit_detail:
        signed = audit_detail["handoff_rows"].get(row.row_id)
        status = signed[0] if signed else "PENDING"
        note = audit_detail["handoff_notes"][signed[3]] if signed else ""
    return _material(
        base,
        row.row_id,
        row.code,
        row.name,
        changes=changes,
        operation=row.operation,
        status=status,
        note=note,
    )


def _legacy_items(base, event, identities):
    """Old IDs and after-values are evidence. Never infer missing old values from the latest edit."""
    d = event.detail
    groups = d.get("line_statuses") or {}
    if event.action == "转交复审" and d.get("handoff_rows"):
        yield base
        for row_id, signed in d["handoff_rows"].items():
            note = d["handoff_notes"][signed[3]]
            values = {
                "decision.status": signed[0],
                "decision.reviewer_name": signed[1],
                "decision.reviewed_at": signed[2],
                "decision.reason": note,
            }
            yield _material(
                base,
                row_id,
                identities().get(row_id),
                status=signed[0],
                note=note,
                operation="snapshot",
                changes=[_change(k, None, v, False) for k, v in values.items()],
            )
        return
    if event.action == "修改计划" and d.get("changes"):
        for change in d["changes"]:
            row_id = change.get("id")
            if row_id:
                fields = {**(change.get("values") or {}), **(change.get("reference") or {})}
                # Legacy requests can include unchanged fields. Present them as submitted values.
                yield _material(
                    base,
                    row_id,
                    identities().get(row_id),
                    operation="submitted_values",
                    changes=[_change("input." + k, None, v, False) for k, v in fields.items()],
                )
        return
    if event.action == "保存行复审" and d.get("ids") and not groups:
        status = d.get("decision")
        if status == "APPROVED" and d.get("exception_approved") != 0:
            status = (
                "EXCEPTION_APPROVED"
                if d.get("exception_approved") == len(d["ids"])
                else "APPROVAL_UNSPECIFIED"
            )
        groups = {status: d["ids"]}
    if groups or d.get("ids"):
        if event.action in ("完成终审", "退回修改"):
            yield base
        explicit_codes = dict(zip(d.get("ids", []), d.get("material_codes", [])))
        for status, ids in (groups or {"": d["ids"]}).items():
            for row_id in ids:
                yield _material(
                    base, row_id, explicit_codes.get(row_id) or identities().get(row_id), status=status or ""
                )
        return
    yield base


def _matches(item, q):
    return (
        not q
        or any(
            q in str(item[k] or "").casefold()
            for k in (
                "material_code",
                "material_name",
                "actor",
                "actor_id",
                "action",
                "note",
                "recipient",
                "row_id",
            )
        )
        or any(
            q in label.casefold()
            for name in ("actor_display", "recipient_display")
            for label in item.get(name, {}).values()
        )
    )


def _criteria(db, batch, version, handoff, until):
    frozen = handoff_event(db, batch, version, handoff)
    if frozen:
        cutoff = (frozen.created_at, frozen.id)
        if not until or cutoff[0] <= until[0]:
            # At a handoff only the selected event itself is provable at its exact timestamp.
            keep_handoff = not until or cutoff <= until
            until = (cutoff[0], cutoff[1] if keep_handoff else None, "handoff")
    return frozen, until


def _page_counts(db, batch, version, until, key_filter, text_filter, event_id):
    """Count material groups in one indexed scan, including zero matches for scoped searches."""
    query = (
        select(
            MaterialEvent.audit_id,
            func.sum(case((key_filter, 1), else_=0)),
            func.sum(case((and_(key_filter, text_filter), 1), else_=0)),
        )
        .join(Version, Version.id == MaterialEvent.version_id)
        .where(MaterialEvent.batch_id == batch.id, Version.seq <= version.seq)
    )
    if until:
        query = query.join(Audit, Audit.id == MaterialEvent.audit_id).where(
            _within(Audit.created_at, Audit.id, until)
        )
    if event_id:
        query = query.where(MaterialEvent.audit_id == event_id)
    return {
        event: (count, matched)
        for event, count, matched in db.execute(query.group_by(MaterialEvent.audit_id))
    }


def _one(entry):
    return lambda start, stop: islice((entry,), start, stop)


def _summary_group(base, material_count, matched_count, fetch, affected_count):
    def summary(start, stop):
        if start or stop == 0:
            return
        # Only a genuinely single-line operation can expose its fields at the top level.
        entry = next(fetch(0, 1)) if material_count == affected_count == 1 else base
        yield {
            **entry,
            "affected_count": affected_count,
            "material_count": material_count,
            "matched_count": matched_count,
        }

    return 1, base["legacy"], summary


def _legacy_group(base, event, identities, wanted, q, summary, details):
    recorded = list(_legacy_items(base, event, identities))
    lines = [
        row
        for row in recorded
        if row["scope"] == "material" and (wanted is None or row["material_code"].casefold() in wanted)
    ]
    matched = [row for row in lines if _matches(base, q) or _matches(row, q)]
    plan_match = (
        any(row["scope"] == "plan" for row in recorded)
        and _matches(base, q)
        and (wanted is None or base["action"] in PLAN_STEPS)
    )
    if not matched and (details or not plan_match):
        return

    def fetch(start, stop):
        return islice(matched, start, stop)

    if summary:
        # Old exports may have recorded the row count without the material identities.
        d = event.detail
        reported = None
        if wanted is None:
            if event.action in ("下载文件", "创建导出", "完成终审"):
                reported = d.get("rows")
            elif event.action in ("添加计划行", "保存行复审", "取消复审", "放行备料"):
                reported = d.get("count")
            elif event.action == "转交复审":
                reported = (d.get("progress") or {}).get("total")
        affected = max(len(lines), reported) if isinstance(reported, int) else len(lines) or None
        yield _summary_group(base, len(lines), len(matched), fetch, affected)
    elif matched:
        yield len(matched), True, fetch
    else:
        yield 1, True, _one(base)


def _groups(db, batch, version, until, *, codes=None, q="", reverse=False, summary=False, event_id=""):
    wanted = {c.strip().casefold() for c in codes} if codes is not None else None
    keys = {material_key(c) for c in wanted} if wanted is not None else None
    q = q.strip().casefold()
    key_filter = MaterialEvent.material_key.in_(keys) if keys is not None else true()
    pattern = "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    text_filter = (
        or_(
            MaterialEvent.code.ilike(pattern, escape="!"),
            MaterialEvent.name.ilike(pattern, escape="!"),
            MaterialEvent.row_id.ilike(pattern, escape="!"),
        )
        if q
        else true()
    )
    counted = reverse or summary or bool(event_id)
    counts = _page_counts(db, batch, version, until, key_filter, text_filter, event_id) if counted else {}
    legacy_ids = {}
    found = False
    single_counts = counts if summary and not reverse else {}
    for event, name, seq, single_row in _events(
        db, batch, version, until, reverse, event_id, single_counts, key_filter
    ):
        found = True
        base = _base(event, name, seq)
        if base["legacy"]:

            def identities():
                if event.version_id not in legacy_ids:
                    # A line ID is tied to an immutable material number. Descriptions, quantities and
                    # decisions can change; never read those from a later snapshot to fill an old event.
                    rows = db.scalar(select(Version.items).where(Version.id == event.version_id))
                    legacy_ids[event.version_id] = {r["id"]: r["input"]["material_code"] for r in rows}
                return legacy_ids[event.version_id]

            yield from _legacy_group(base, event, identities, wanted, q, summary, bool(event_id))
            continue
        rows = select(*LINE_COLUMNS).where(MaterialEvent.audit_id == event.id, key_filter)
        apply_text = bool(q and not _matches(base, q))
        if apply_text:
            rows = rows.where(text_filter)
        material_count, text_count = counts.get(event.id, (0, 0))
        count = (text_count if apply_text else material_count) if counted else None

        def material_items(start, stop, rows=rows, base=base, detail=event.detail, single=single_row):
            statuses = {
                row_id: status
                for status, ids in (detail.get("line_statuses") or {}).items()
                for row_id in ids
            }
            if single is not None:
                if start == 0 and stop != 0:
                    yield _new_item(base, single, detail, statuses)
                return
            query = rows.order_by(MaterialEvent.code, MaterialEvent.row_id)
            if start:
                query = query.offset(start)
            if stop is not None:
                query = query.limit(stop - start)
            for row in db.execute(query.execution_options(yield_per=256)):
                yield _new_item(base, row, detail, statuses)

        if summary and count:
            yield _summary_group(base, material_count, count, material_items, material_count)
        elif count != 0:
            yield count, False, material_items
        # Empty plan creation and non-line actions use the plan audit.
        if (
            not event_id
            and count in (None, 0)
            and _matches(base, q)
            and (wanted is None or base["action"] in PLAN_STEPS)
        ):
            empty = (
                event.id not in counts
                if counted
                else db.scalar(
                    select(MaterialEvent.row_id).where(MaterialEvent.audit_id == event.id).limit(1)
                )
                is None
            )
            if empty:
                yield _summary_group(base, 0, 0, None, 0) if summary else (1, False, _one(base))
    if event_id and not found:
        raise HTTPException(404, "当前记录范围内没有这次操作")


def event_summaries(db, batch, version, until, *, codes=None, q="", reverse=False):
    """One operation per audit ID, ordered by time, within the same scope as material details."""
    for _, _, fetch in _groups(db, batch, version, until, codes=codes, q=q, reverse=reverse, summary=True):
        yield from fetch(0, 1)


def page(db, batch, version, material_code="", handoff="", page=1, q="", event_id=""):
    frozen, until = _criteria(db, batch, version, handoff, None)
    start = (max(1, page) - 1) * PAGE_SIZE
    total, legacy = 0, False
    items = []
    for count, partial, fetch in _groups(
        db,
        batch,
        version,
        until,
        codes={material_code} if material_code else None,
        q=q,
        reverse=True,
        summary=not (material_code or event_id),
        event_id=event_id,
    ):
        legacy |= partial
        first = max(0, start - total)
        last = min(count, start + PAGE_SIZE - total)
        if first < last:
            items.extend(fetch(first, last))
        total += count
    transfers = review_ledger.transfers(db, batch, version) if not (material_code or event_id) else []
    if until:
        transfers = [t for t in transfers if _within(t["at"], t["id"], until)]
    return {
        "items": items,
        "total": total,
        "page": max(1, page),
        "page_size": PAGE_SIZE,
        "legacy_partial": legacy,
        "transfers": transfers,
        "ambiguous_handoff": review_ledger.has_tied_events(db, batch, version, frozen),
    }
