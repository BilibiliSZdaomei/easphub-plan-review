"""Team-only product statistics. Do not expose individual sessions or raw import errors."""

from collections import Counter, defaultdict
from itertools import chain
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from .markets import market_key, EUROPE
from .snapshot_scope import shared_access
from .models import Job, ReviewVisit, Warehouse
from .usage_retention import REPORT_DAYS
from .work_rounds import FINISHED, decision_groups, review_operations


def reason(message):
    text = str(message or "").lower()
    for code, words in (
        ("format", ("xlsx", "excel", "zip", "工作簿", "文件格式", "文件损坏", "格式不支持")),
        ("mapping", ("映射", "表头", "缺少列", "字段", "工作表", "模板", "sheet")),
        ("duplicate", ("重复", "duplicate")),
        ("quantity", ("海运", "空运", "数量", "数字", "数值", "负数")),
        ("material", ("物料", "sku", "编码", "主数据")),
        ("capacity", ("超出", "大小", "限制", "过大", "上限")),
    ):
        if any(w in text for w in words):
            return code
    return "other"


def imports(db, user, s):
    # One primary reason per blocked or failed file, regardless of the number of affected lines.
    warehouses = list(user.warehouses)
    if not s.market and not s.warehouse and shared_access(db, user)[1]:
        warehouses.append(EUROPE)
    query = (
        select(
            Job.state,
            Job.error,
            func.json_extract(Job.result, "$.issues[0].message"),
            func.json_extract(Job.result, "$.issues[0].row"),
            Warehouse.market,
        )
        .outerjoin(Warehouse, Warehouse.code == Job.warehouse)
        .where(
            Job.kind == "import",
            Job.warehouse.in_(warehouses),
            Job.state.in_(("DONE", "FAILED")),
            Job.created_at >= s.start,
            Job.created_at <= s.end + "T23:59:59.999999+00:00",
        )
    )
    if s.warehouse:
        query = query.where(Job.warehouse == s.warehouse)
    reasons = Counter()
    files = 0
    for state, error, issue, row, market in db.execute(query):
        if s.market and s.market != market_key(market):
            continue
        files += 1
        if state == "FAILED" or issue is not None or row is not None:
            reasons[reason(error or issue)] += 1
    return dict(files=files, blocked=sum(reasons.values()), reasons=reasons.most_common())


class ProductUsage:
    """Keep three counters per observed round instead of retaining all material records."""

    def __init__(self):
        self.cutoff = datetime.now(timezone.utc).date() - timedelta(days=REPORT_DAYS - 1)
        self.visits = defaultdict(list)
        self.counts = {}
        self.rounds = []

    def prepare(self, db, ids):
        query = select(ReviewVisit).where(ReviewVisit.version_id.in_(ids), ReviewVisit.day >= self.cutoff)
        for visit in db.scalars(query):
            self.visits[visit.version_id].append(visit)

    def collect(self, context, rows):
        rd = context.rd
        records = iter(rows)
        first = next(records, None)
        if first is None:
            return
        self.rounds.append((rd, context.version.state, context.closed))
        if not self.visits.get(rd.version):
            return

        edits = Counter()
        for event in review_operations(context.events):
            if event.action == "保存行复审":
                for ids in decision_groups(event).values():
                    edits.update(ids)
        decided = revised = extra = 0
        for row in chain((first,), records):
            decided += bool((row.get("decision") or {}).get("status"))
            count = edits[row["id"]]
            if count > 1:
                revised += 1
                extra += count - 1
        self.counts[rd.version] = dict(decided=decided, revised=revised, extra=extra)

    def report(self, db, user, s):
        observed = []
        builds = defaultdict(list)
        mixed = 0
        for item in self.rounds:
            rd = item[0]
            sources = {v.build for v in self.visits.get(rd.version, ())}
            if sources:
                observed.append(item)
                if len(sources) == 1:
                    builds[sources.pop()].append(item)
                else:
                    mixed += 1
        return dict(
            total=aggregate(observed, self.counts, self.visits),
            eligible=len(self.rounds),
            mixed=mixed,
            cutoff=self.cutoff,
            imports=imports(db, user, s),
            groups=[
                dict(key=str(k), **aggregate(builds[k], self.counts, self.visits)) for k in sorted(builds)
            ],
        )


def aggregate(cohort, versions, visits):
    totals = Counter()
    completed = Counter()
    for rd, state, _ in cohort:
        counters = Counter()
        for visit in visits[rd.version]:
            c = visit.totals
            counters.update(c)
            counters["sessions"] += 1
            counters["focused"] += int(bool(c.get("focus")))
            counters["keyboard"] += int(bool(c.get("shortcuts")))
            counters["ended"] += int(bool(c.get("exit") or c.get("completed")))
        totals.update(counters)
        counts = versions[rd.version]
        totals.update(counts)
        if state in FINISHED and counters["started"] and counters["completed"] and counters["active_ms"]:
            completed.update(counters)
            completed["rounds"] += 1
            completed["lines"] += rd.size
            completed["decided"] += counts["decided"]
            completed["revised"] += counts["revised"]
    return dict(versions=len(cohort), usage=dict(totals), complete=dict(completed))
