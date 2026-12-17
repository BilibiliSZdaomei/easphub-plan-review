"""Work-record lenses. Only consume the authorized rounds streamed by work_rounds."""

from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select

from . import releases
from .governance import effective_input
from .material_capture import material_key
from .models import Audit, MaterialEvent, ReleaseObservation
from .review_efficiency import flags
from .v4 import amount
from .version_rows import read_snapshot
from .work_evidence import LineFields, grade, material_line
from .work_rounds import (
    FINISHED,
    OPEN,
    Round,
    RoundSource,
    authorized_rounds,
    decision_groups,
    review_operations,
)
from .work_metrics import RETURNS, base, collaboration, evidence, examples, issues, outcome
from .work_experience import ProductUsage

Lens = Literal["", "materials", "rules", "collaboration", "experience", "versions", "outcomes"]
Dimension = Literal[
    "tags",
    "material",
    "local",
    "transport",
    "value",
    "sales",
    "stock",
    "market",
    "warehouse",
    "standard",
    "signals",
    "formula",
    "decision",
]


def bucket(line, row, rd, dimension, signals):
    if dimension == "tags":
        return line.tags or ("ordinary",)
    if dimension == "signals":
        return signals
    if dimension in ("local", "material"):
        return [getattr(line, dimension) or "unknown"]
    if dimension in ("market", "warehouse", "standard"):
        return [getattr(rd, dimension)]
    if dimension == "transport":
        if None in (line.sea, line.air):
            return ["unknown"]
        return ["mixed" if line.sea and line.air else "sea" if line.sea else "air" if line.air else "none"]
    data = effective_input(row)
    result = row["result"]
    if dimension == "formula":
        return [result.get("rule_id") or "unknown"]
    if dimension == "value":
        price = amount((result.get("v4_basis") or {}).get("fob_usd"))
        mid, high = map(amount, rd.price_limits)
        if None not in (price, mid, high) and price >= 0:
            return ["high" if price > high else "medium" if price >= mid else "low"]
    if dimension == "stock":
        stock = amount(data.get("on_hand_qty"))
        lower, upper = amount(result.get("lower")), amount(result.get("upper"))
        if None not in (stock, lower, upper) and lower <= upper:
            return ["low" if stock < lower else "high" if stock > upper else "within"]
    if dimension == "sales":
        sales = [amount(data.get(k)) for k in ("avg_sales_3m", "avg_sales_6m")]
        if any(x is not None and x > 0 for x in sales):
            return ["selling"]
        if all(x == 0 for x in sales):
            return ["noSales"]
    if dimension == "decision":
        return [(row.get("decision") or {}).get("status") or "unknown"]
    return ["unknown"]


@dataclass(slots=True)
class Record:
    rd: Round
    code: str
    name: str
    rid: str
    status: str
    groups: tuple
    signals: list | tuple
    edits: int
    active: float | None
    returned: bool
    released: bool
    reason: str
    note: bool
    qty: tuple
    explanation: tuple
    trial: tuple | None
    missing: bool | None
    closed: str
    state: str
    next: object = None
    suggestion: object = None
    initial: tuple | None = None
    observation: object = None

    def locate(self):
        return dict(
            batch=self.rd.batch,
            version=self.rd.version,
            seq=self.rd.seq,
            code=self.code,
            name=self.name,
            number=self.rd.number,
            warehouse=self.rd.warehouse,
        )


def first_inputs(db, ids):
    """Reconstruct the first calculated draft, not the already corrected submission."""
    query = (
        select(MaterialEvent.version_id, MaterialEvent.row_id, MaterialEvent.after)
        .join(Audit, MaterialEvent.audit_id == Audit.id)
        .where(MaterialEvent.version_id.in_(ids), MaterialEvent.operation == "added")
        .order_by(Audit.created_at, Audit.id)
    )
    initial = {}
    for version, rid, data in db.execute(query):
        if "result.quantity_status" not in data:
            continue
        if not any(data.get(key) not in (None, "") for key in ("input.sea_plan_qty", "input.air_plan_qty")):
            continue
        qty = tuple(amount(data.get("input." + k + "_plan_qty") or 0) for k in ("sea", "air"))
        warn = bool(
            data.get("result.quantity_status") in ("ABOVE", "BELOW")
            or data.get("result.turnover_warning")
            or data.get("result.manual_flags")
            or data.get("result.delay_replenishment")
            or data.get("result.data_status") in ("ERROR", "PENDING")
            or data.get("result.warnings")
        )
        initial.setdefault((version, rid), (qty, amount(data.get("result.suggested_sea_qty")), warn))
    return initial


def grade_options(items):
    local, material = set(), set()
    for row in items:
        data = effective_input(row)
        local.add(grade(data.get("local_abc")) or "__blank__")
        material.add(grade(data.get("material_abc")) or "__blank__")
    return local, material


class WorkAnalysis:
    def __init__(self, selection, lens, dimension, standard, size):
        self.s = selection
        self.lens = lens
        self.dimension = dimension
        self.standard = standard
        self.size = size
        self.classes = defaultdict(set)
        self.rows = []
        self.rounds = []
        self.previous = {}
        self.batch = None
        self.product = ProductUsage() if lens in ("experience", "versions") else None
        self.fields = LineFields(
            tags=bool(selection.tag)
            or (dimension == "tags" and not self.product and lens != "collaboration"),
            quantities=lens in ("rules", "collaboration")
            or (not self.product and dimension == "transport"),
            reference=lens == "rules",
        )
        self.initial = {}
        self.observations = {}

    def options(self):
        return {k: sorted(self.classes[k]) for k in ("local", "material", "standards", "warehouses")}

    def read(self, db, user):
        for chunk in authorized_rounds(db, user, self.s, analysis=True, need_tags=self.fields.tags):
            matched = [ctx for ctx in chunk if self.accept(ctx)]
            if not matched:
                continue
            self.prepare(db, matched)
            for ctx in matched:
                if self.product or (self.lens == "outcomes" and not ctx.released):
                    # These lenses are team-only. The options still cover non-released
                    # versions and the unfiltered material population.
                    local, material = read_snapshot(db, ctx.version).project(grade_options)
                    self.classes["local"].update(local)
                    self.classes["material"].update(material)
                    if self.product:
                        self.product.collect(ctx, self.product_rows(ctx))
                else:
                    self.collect(ctx)

    def product_rows(self, ctx):
        rows = ctx.version.items
        if not (self.s.tag or self.s.material or self.s.local):
            return rows
        return (
            row
            for row in rows
            if self.s.matches(material_line(row, ctx.rule, ctx.fluids, fields=self.fields))
        )

    def prepare(self, db, chunk):
        ids = [ctx.version.id for ctx in chunk]
        if self.product:
            self.product.prepare(db, ids)
        elif self.lens == "rules":
            self.initial = first_inputs(db, ids)
        elif self.lens == "outcomes":
            ids = [ctx.version.id for ctx in chunk if ctx.released]
            if not ids:
                self.observations = {}
                return
            self.observations = {
                (o.version_id, o.row_id): o
                for o in db.scalars(
                    select(ReleaseObservation).where(ReleaseObservation.version_id.in_(ids))
                )
            }

    def accept(self, ctx: RoundSource) -> bool:
        rd, version, submitted = ctx.rd, ctx.version, ctx.submitted
        s = self.s
        if (
            version.state not in (*FINISHED, *OPEN)
            or rd.phase == "VOID"
            or not submitted
            or not s.in_range(rd.period_day if s.clock == "plan" else submitted)
        ):
            return False
        self.classes["standards"].add(rd.standard)
        self.classes["warehouses"].add(rd.warehouse)
        size = "small" if rd.size <= 50 else "medium" if rd.size <= 200 else "large"
        if self.standard and self.standard != rd.standard or self.size and self.size != size:
            return False
        return True

    def collect(self, ctx: RoundSource):
        rd, version, closed, assignee = ctx.rd, ctx.version, ctx.closed, ctx.assignee
        s = self.s
        rules = self.lens == "rules"
        collaboration = self.lens == "collaboration"
        personal = s.person and (s.role == "reviewer" or s.person != rd.owner)
        back = ctx.returned.detail if ctx.returned else {}
        flagged = set(back.get("ids") or ())
        changes = defaultdict(list)
        for e in review_operations(ctx.events):
            if personal and e.user_id != s.person:
                continue
            if e.action == "保存行复审":
                for status, ids in decision_groups(e).items():
                    for rid in ids:
                        changes[rid].append((status, e.detail.get("interaction") or {}))
        if self.batch != rd.batch:
            self.previous.clear()
            self.batch = rd.batch
        count = len(self.rows)
        for row in version.items:
            rid = row["id"]
            decision = row.get("decision") or {}
            history = changes.get(rid, [])
            own = decision.get("reviewer_id") == s.person
            if personal and not own and not history and not (assignee == s.person and not decision):
                continue
            line = material_line(row, ctx.rule, ctx.fluids, fields=self.fields)
            self.classes["local"].add(line.local or "__blank__")
            self.classes["material"].add(line.material or "__blank__")
            if not s.matches(line):
                continue
            status = (
                decision.get("status", "") if not personal or own else history[-1][0] if history else ""
            )
            released = ctx.released and decision.get("status") in releases.APPROVED
            if self.lens == "outcomes" and not released:
                continue
            returned = (
                version.state in RETURNS
                and not released
                and (
                    rid in flagged
                    or decision.get("status") in releases.REJECTED
                    or not flagged
                    and version.state == "RETURNED"
                )
            )
            note = str(decision.get("reason") or back.get("reason") or "").strip() if returned else ""
            reason = str(decision.get("reason_code") or note).strip() if returned else ""
            active = [
                meta["active_ms"] / 1000
                for _, meta in history
                if meta.get("mode") == "detail" and meta.get("active_ms")
            ]
            signals = flags(row) if rules or self.dimension == "signals" else ()
            explanation = ()
            if collaboration:
                data = effective_input(row)
                explanation = tuple(
                    str(data.get(k) or "").strip() for k in ("reason", "reason_code", "air_reason")
                )
            current = Record(
                rd,
                line.code,
                line.name,
                rid,
                status,
                () if collaboration else bucket(line, row, rd, self.dimension, signals),
                signals,
                len(history),
                sum(active) if active else None,
                returned,
                released,
                reason,
                bool(note),
                (line.sea, line.air),
                explanation,
                (amount(decision.get("adjusted_plan")), amount(decision.get("adjusted_air")))
                if rules and any(decision.get(k) is not None for k in ("adjusted_plan", "adjusted_air")) else None,
                line.reference_missing,
                closed,
                version.state,
                initial=self.initial.get((rd.version, rid)),
                observation=self.observations.get((rd.version, rid)),
            )
            if rules or collaboration:
                key = material_key(line.code)
                prior = self.previous.get(key)
                if prior and prior.returned and prior.rd.seq + 1 == rd.seq:
                    prior.next = current
                    if rules and not current.initial and prior.rd.rule_id == rd.rule_id:
                        current.initial = (prior.qty, prior.suggestion, prior.signals != ["clear"])
                if returned and rules:
                    current.suggestion = amount(row["result"].get("suggested_sea_qty"))
                self.previous[key] = current
            self.rows.append(current)
        if len(self.rows) > count:
            self.rounds.append((rd, version.state, closed))

    def report(self, db, user, template=False):
        rows = self.rows
        if self.product:
            return self.product.report(db, user, self.s)
        groups = defaultdict(list)
        for r in rows:
            for key in r.groups:
                groups[key].append(r)
        if self.lens == "collaboration":
            by_warehouse = defaultdict(list)
            cohorts = defaultdict(list)
            for r in rows:
                by_warehouse[r.rd.warehouse].append(r)
            for item in self.rounds:
                cohorts[item[0].warehouse].append(item)
            return dict(
                total=collaboration(rows, self.rounds),
                groups=[
                    dict(key=k, **collaboration(group, cohorts[k])) for k, group in by_warehouse.items()
                ],
            )
        aggregate = {"rules": issues, "outcomes": outcome, "materials": base}[self.lens]
        extra = {}
        if self.lens == "materials":
            extra = examples(rows)
        if self.lens == "outcomes" and template:
            extra = dict(
                template=[
                    dict(
                        **r.locate(),
                        release=r.closed[:10],
                        **(
                            {
                                k: getattr(r.observation, k)
                                for k in ("start", "end", "sales", "stock", "demand", "filled")
                            }
                            if r.observation
                            else {}
                        ),
                    )
                    for r in rows
                ]
            )
        return dict(
            total=aggregate(rows),
            groups=[
                dict(key=k, **aggregate(group), evidence=evidence(group))
                for k, group in sorted(groups.items(), key=lambda p: -len(p[1]))
            ],
            **extra,
        )
