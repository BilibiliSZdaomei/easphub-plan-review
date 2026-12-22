"""Whole-draft warnings with a read-only overlay for the quantities being edited."""

import json
from collections import OrderedDict
from hashlib import sha256
from heapq import merge
from itertools import islice
from threading import Lock
from typing import NamedTuple

from .exceptions import business_warnings, demand
from .plans.calculation import plan_result, stock_basis_errors
from .plans.quantities import declaration_errors
from .rules import MODEL_V3, corrected_v3, sales_input_errors

GROUPS = ("required", "returned", "advisory", "above", "below", "delay", "air", "manual")
PRIORITY = {"returned": 0, "required": 1, "advisory": 2}
PAGE_SIZE = 8
_saved_warnings = OrderedDict()
_cache_lock = Lock()
# A burst of edits can otherwise start several cold calculations for the same plan.
_build_locks = tuple(Lock() for _ in range(32))


def row_warnings(source, rule, snapshot_id):
    required = sales_input_errors(source) if corrected_v3(rule.package) else []
    required.extend(stock_basis_errors(source, rule.package))
    required.extend(declaration_errors(source))
    required_fields = {err["field"] for err in required}
    result = plan_result(source, rule, snapshot_id)
    advisory = [
        issue for issue in business_warnings({"result": result}) if issue["field"] not in required_fields
    ]
    return required, advisory


class Issues(NamedTuple):
    digest: bytes
    pairs: tuple
    kinds: tuple
    messages: tuple
    reminders: int


class Index(NamedTuple):
    revision: int
    positions: dict
    entries: list
    ordered: list
    counts: dict
    reminders: int


def classify(row, source, rule, snapshot_id, digest=b""):
    required, advisory = row_warnings(source, rule, snapshot_id)
    returned = bool(row.get("return_requested"))
    kinds = [
        key
        for key, present in (("returned", returned), ("required", required), ("advisory", advisory))
        if present
    ]
    for issue in advisory:
        tag = {
            "delay": "delay",
            "AIR": "air",
            "MANUAL": "manual",
            "review_mode": "manual",
            "quantity": "above" if issue["message"] == "高于库存上限" else "below",
        }.get(issue["field"])
        if tag and tag not in kinds:
            kinds.append(tag)
    pairs = tuple((error["field"], error["message"]) for error in required + advisory)
    messages = (
        ["上轮要求修改" + (" · " + row["return_reason"] if row.get("return_reason") else "")]
        if returned
        else []
    )
    messages.extend(text for _, text in pairs if text)
    return Issues(digest, pairs, tuple(kinds), tuple(dict.fromkeys(messages)), len(pairs) + int(returned))


def sort_key(row, entry, pos):
    # Position breaks ties in the same order as the original stable sort.
    return PRIORITY[entry.kinds[0]], row["input"]["material_code"], pos


def build_index(version, rule, previous):
    positions = {}
    entries, ordered = [], []
    counts = dict.fromkeys(GROUPS, 0)
    reminders = 0
    for pos, row in enumerate(version.items):
        rid = row["id"]
        positions[rid] = pos
        # A previous result may predate the current submission logic. Reuse only
        # warnings calculated here, and only for exactly the same source fields.
        payload = (row["input"], row.get("return_requested"), row.get("return_reason"))
        digest = sha256(json.dumps(payload, ensure_ascii=False).encode()).digest()
        old = previous.entries[previous.positions[rid]] if previous and rid in previous.positions else None
        entry = (
            old
            if old and old.digest == digest
            else classify(row, row["input"], rule, version.snapshot_id, digest)
        )
        entries.append(entry)
        reminders += entry.reminders
        for key in entry.kinds:
            counts[key] += 1
        if entry.kinds:
            ordered.append(sort_key(row, entry, pos))
    ordered.sort()
    return Index(version.revision, positions, entries, ordered, counts, reminders)


def saved_warnings(version, rule, namespace):
    if namespace is None:
        return build_index(version, rule, None)
    # Called only after authorization against a committed, read-only snapshot.
    # Published rule and snapshot identifiers separate incompatible baselines.
    key = namespace, version.id, rule.id, version.snapshot_id
    with _build_locks[hash(key) % len(_build_locks)]:
        with _cache_lock:
            previous = _saved_warnings.get(key)
            if previous and previous.revision == version.revision:
                _saved_warnings.move_to_end(key)
                return previous
        result = build_index(version, rule, previous)
        with _cache_lock:
            if previous is None or previous.revision < version.revision:
                _saved_warnings[key] = result
                _saved_warnings.move_to_end(key)
                while (
                    len(_saved_warnings) > 8
                    or sum(len(idx.entries) for idx in _saved_warnings.values()) > 20000
                ):
                    _saved_warnings.popitem(last=False)
        return result


def issue_preview(version, rule, edits, group="all", page=1, *, namespace=None):
    from .quantity_review import quantity_change

    demand(group in ("all", *GROUPS), "未知的问题类型")
    demand(isinstance(page, int) and not isinstance(page, bool) and 1 <= page <= 10000, "页码无效")
    demand(isinstance(edits, dict) and len(edits) <= 10000, "数量预览格式无效")
    for values in edits.values():
        demand(
            isinstance(values, dict)
            and set(values) <= {"sea_plan_qty", "air_plan_qty"}
            and all(isinstance(v, str) and len(v) <= 80 for v in values.values()),
            "仅可预览本期海空计划数量",
        )
    base = saved_warnings(version, rule, namespace)
    demand(edits.keys() <= base.positions.keys(), "部分计划行已变更，请刷新后重试", 409)
    counts = base.counts.copy()
    affected, reminders = len(base.ordered), base.reminders
    overlay, additions, changes = {}, [], []
    newly_flagged = 0
    for rid in sorted(edits, key=base.positions.get):
        pos = base.positions[rid]
        row = version.items[pos]
        source = {**row["input"], **edits[rid]}
        changes.append((row["input"], source))
        prior = base.entries[pos]
        current = classify(row, source, rule, version.snapshot_id)
        overlay[pos] = current
        newly_flagged += any(pair not in prior.pairs for pair in current.pairs)
        for key in prior.kinds:
            counts[key] -= 1
        for key in current.kinds:
            counts[key] += 1
        affected += bool(current.kinds) - bool(prior.kinds)
        reminders += current.reminders - prior.reminders
        if current.kinds:
            additions.append(sort_key(row, current, pos))

    matched = affected if group == "all" else counts[group]
    last = max(1, (matched + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, last)
    ordered = base.ordered
    if overlay:
        ordered = merge((key for key in base.ordered if key[2] not in overlay), sorted(additions))
    selected = (
        pos for _, _, pos in ordered if group == "all" or group in overlay.get(pos, base.entries[pos]).kinds
    )
    rows = []
    for pos in islice(selected, (page - 1) * PAGE_SIZE, page * PAGE_SIZE):
        row = version.items[pos]
        entry = overlay.get(pos, base.entries[pos])
        rows.append(
            {
                "id": row["id"],
                "material_code": row["input"]["material_code"],
                "material_name": row["input"].get("material_name", ""),
                "groups": list(entry.kinds),
                "messages": list(entry.messages),
            }
        )
    package = rule.package
    return {
        "revision": version.revision,
        "total": len(version.items),
        "affected": affected,
        "reminders": reminders,
        "counts": counts,
        "edit_impact": quantity_change(*zip(*changes)) if changes else None,
        "newly_flagged": newly_flagged,
        "change_rule": package.get("model") == MODEL_V3 and not corrected_v3(package),
        "page": page,
        "pages": last,
        "matched": matched,
        "rows": rows,
    }
