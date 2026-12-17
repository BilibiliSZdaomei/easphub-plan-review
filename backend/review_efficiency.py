"""Timing and outcomes of submitted rounds. Elapsed and foreground time use separate clocks."""
from collections import Counter, defaultdict
from datetime import datetime
from math import ceil
from statistics import median

from .exceptions import business_warnings
from .work_rounds import FINISHED, OPEN, decision_groups

DIMENSIONS = ('tags', 'material', 'local', 'signals')
PAGE_SIZE = 10


def stamp(at):
    if not at:
        return None
    try:
        d = datetime.fromisoformat(at)
        return d if d.tzinfo else None
    except (TypeError, ValueError):
        return None


def between(start, end):
    if start and end and end >= start:
        return round((end-start).total_seconds(), 3)
    return None


def stats(samples):
    values = sorted(x for x in samples if x is not None)
    n = len(values)
    return dict(n=n, mean=round(sum(values)/n, 3) if n else None,
                median=round(median(values), 3) if n else None,
                p90=values[ceil(.9*n)-1] if n else None)


def flags(row):
    r = row['result']
    kinds = []
    if r.get('quantity_status') in ('ABOVE', 'BELOW'):
        kinds.append(r['quantity_status'])
    if r.get('delay_replenishment'):
        kinds.append('delay')
    if r.get('data_status') in ('ERROR', 'PENDING'):
        kinds.append('data')
    if r.get('turnover_warning'):
        kinds.append('turnover')
    kinds.extend(x for x in ('AIR','NO_SEA_RANGE','NO_FLEET','MANUAL','ABC_MISSING','MISSING_RATE','COLLISION') if x in r.get('manual_flags',[]))
    return kinds or ['other' if business_warnings(row) else 'clear']


def ready_time(version, events):
    if not version.items or not all(r.get('decision') and not r['decision'].get('batch') for r in version.items):
        return None
    times = [stamp(r['decision'].get('reviewed_at')) for r in version.items]
    for ev in events:
        if ev.action in ('撤销明细操作','重做明细操作') and ev.detail.get('operation') in ('复审决定', '取消复审'):
            times.append(stamp(ev.created_at))
    if not all(times):
        return None
    # Inherited decisions cannot start a new round's clock before submission.
    start = stamp(version.submitted_at)
    return max(max(times), start) if start else None


def pending_final(rd, version, assignee, lines, selection, events):
    if rd.phase != 'IN_REVIEW' or not version.items or not all(r.get('decision') for r in version.items):
        return None
    members = {rd.owner} if selection.role == 'planner' else {assignee}
    if selection.role == 'combined':
        members.add(rd.owner)
    if selection.person and selection.person not in members:
        return None
    if not any(selection.matches(line) for line in lines.values()):
        return None
    last = ready_time(version, events)
    return dict(batch=rd.batch, version=rd.version, title=rd.title, number=rd.number,
                warehouse=rd.warehouse, seq=rd.seq, size=rd.size,
                rejected=sum(r['decision'].get('status') in ('REJECTED','RETURNED') for r in version.items),
                since=last.isoformat() if last else None, assigned=bool(assignee))


def example_priority(item):
    return (item['edits'], item['sample'] or 0, item['lag'] or 0)


class Group:
    """Each material appears once per version and per label, even after a handoff."""
    def __init__(self):
        self.count = self.reviewed = self.revised = self.exceptions = self.declined = 0
        self.manual = self.bulk = self.automatic = self.quick = self.trial = 0
        self.lag, self.active, self.load, self.examples = [], [], [], []

    def include(self, item, sample):
        self.count += 1
        self.reviewed += bool(item['status'])
        self.revised += item['edits'] > 1
        self.exceptions += item['status'] == 'EXCEPTION_APPROVED'
        self.declined += item['status'] in ('REJECTED','RETURNED')
        self.bulk += item['mode'] == 'bulk'
        self.quick += item['mode'] == 'quick'
        self.automatic += item['mode'] == 'auto'
        self.trial += item['trial']
        if item['lag'] is not None:
            self.lag.append(item['lag'])
        for response in sample:
            if response.get('active_ms'):
                self.active.append(response['active_ms']/1000)
            if response.get('load_ms'):
                self.load.append(response['load_ms']/1000)
        if item['sample']:
            self.manual += 1
        # Keep only a few relevant examples to open directly in the review sheet.
        if len(self.examples) < 4 or example_priority(item) > example_priority(self.examples[-1]):
            self.examples.append(item)
            self.examples.sort(key=example_priority, reverse=True)
            del self.examples[4:]

    def report(self):
        return dict(lines=self.count, reviewed=self.reviewed, revised=self.revised, exceptions=self.exceptions,
                    declined=self.declined, bulk=self.bulk, quick=self.quick, automatic=self.automatic,
                    trial=self.trial, measured=self.manual, lag=stats(self.lag), active=stats(self.active),
                    load=stats(self.load), examples=self.examples)


class ReviewEfficiency:
    def __init__(self, selection, focus='', page=1):
        self.s = selection
        self.focus = focus
        self.page = page
        self.focus_rows = []
        self.reasons = Counter()
        self.classes = {'local': set(), 'material': set()}
        self.groups = {dim: defaultdict(Group) for dim in DIMENSIONS}
        self.total = Group()
        self.rounds = []
        self.transfers = []
        self.missing = 0

    def drilldown(self, item, manual, signals):
        if self.focus == 'revised':
            matches = item['edits'] > 1
        elif self.focus == 'exceptions':
            matches = item['status'] == 'EXCEPTION_APPROVED'
        elif self.focus == 'declined':
            matches = item['status'] in ('REJECTED','RETURNED')
        else:
            matches = item['sample'] is not None
        if not matches:
            return
        self.reasons.update(signals)
        self.focus_rows.append(dict(item, signals=signals, first=manual[0][2] if manual else '',
                                    handoff=len({h[0] for h in manual}) > 1))

    def collect(self, rd, version, events, rows, lines, submitted, closed, assignee, operations):
        s = self.s
        if version.state not in (*OPEN, *FINISHED) or rd.phase == 'VOID':
            return
        if not s.in_range(rd.period_day if s.clock == 'plan' else submitted):
            return
        start, end = stamp(submitted), stamp(closed)
        if not start:
            self.missing += 1
            return
        owner = s.role != 'reviewer' and rd.owner == s.person
        saves = defaultdict(list)
        effective = {e.id for e in operations if e.action == '保存行复审'}
        handoffs, pending, first = [], None, None
        for event in events:
            if event.action == '转交复审':
                pending = stamp(event.created_at)
            elif event.id in effective:
                at = stamp(event.created_at)
                if at and at >= start:
                    first = first or at
                    if pending and pending <= at:
                        handoffs.append(between(pending, at))
                        pending = None
        for event in operations:
            at = stamp(event.created_at)
            if not at or at < start:
                continue
            final = event.action == '完成终审'
            meta = event.detail.get('interaction') or {}
            mode = 'auto' if final else meta.get('mode') or ('bulk' if len(event.detail.get('ids') or []) > 1 else 'single')
            for status, ids in decision_groups(event).items():
                for rid in ids:
                    saves[rid].append((event.user_id, at, status, mode, meta))
        claim = next((stamp(e.created_at) for e in events if e.action == '领取复审'), None)
        matched = 0
        for rid, line in lines.items():
            row = rows[rid]
            d = row.get('decision') or {}
            history = saves[rid]
            signed = stamp(d.get('reviewed_at'))
            if not history and signed and signed >= start and not (version.seq > 1 and d == row.get('previous_decision')):
                history = [(d.get('reviewer_id'), signed, d.get('status'), 'auto' if d.get('batch') else 'unknown', {})]
            if s.person and not owner:
                history = [h for h in history if h[0] == s.person]
                if not history and not (assignee == s.person and not d):
                    continue
            self.classes['local'].add(line.local or '__blank__')
            self.classes['material'].add(line.material or '__blank__')
            if not s.matches(line):
                continue
            matched += 1
            manual = [h for h in history if h[3] != 'auto']
            timings = [h[4] for h in manual if h[3] == 'detail']
            durations = [m['active_ms']/1000 for m in timings if m.get('active_ms')]
            current = history[-1] if history else None
            item = dict(batch=rd.batch, version=rd.version, title=rd.title, seq=rd.seq, code=line.code, name=line.name,
                        status=current[2] if current else '', mode=current[3] if current else '',
                        edits=len(manual), lag=between(start, manual[0][1]) if manual else None,
                        sample=round(sum(durations),3) if durations else None,
                        trial=(d.get('adjusted_plan') is not None or d.get('adjusted_air') is not None) and bool(current and current[0]==d.get('reviewer_id')))
            self.total.include(item, timings)
            signals = flags(row)
            if self.focus:
                self.drilldown(item, manual, signals)
            labels = {'tags':line.tags or ('untagged',), 'material':(line.material or '__blank__',),
                      'local':(line.local or '__blank__',), 'signals':signals}
            for dim, keys in labels.items():
                for key in keys:
                    self.groups[dim][key].include(item, timings)
        if not matched:
            return
        if version.state in FINISHED and between(start, end) is None:
            self.missing += 1
        self.transfers.extend(handoffs)
        self.rounds.append(dict(batch=rd.batch, version=rd.version, title=rd.title, number=rd.number,
            seq=rd.seq, warehouse=rd.warehouse, size=rd.size, matched=matched, state=version.state,
            submitted=submitted, claim=between(start,claim), first=between(start,first),
            close=between(start,end) if version.state in FINISHED else None,
            final=between(ready_time(version,events),end) if version.state in ('APPROVED','REJECTED','RELEASED_WITH_RETURNS') else None,
            resubmit=between(stamp(version.created_at),start) if version.seq>1 else None))

    def report(self):
        pages = max(1, ceil(len(self.focus_rows)/PAGE_SIZE))
        page = min(self.page, pages)
        self.focus_rows.sort(key=example_priority, reverse=True)
        detail = dict(key=self.focus, page=page, pages=pages, total=len(self.focus_rows),
                      signals=self.reasons.most_common(3), rows=self.focus_rows[(page-1)*PAGE_SIZE:page*PAGE_SIZE])
        return dict(total=self.total.report(), detail=detail,
                    rounds=sorted(self.rounds,key=lambda r:r['submitted'], reverse=True),
                    missing=self.missing, transfers=stats(self.transfers),
                    times={name:stats(r[name] for r in self.rounds) for name in ('claim','first','close','resubmit','final')},
                    groups={dim:[dict(key=k,**g.report()) for k,g in sorted(groups.items(),key=lambda p:-p[1].count)]
                            for dim,groups in self.groups.items()})
