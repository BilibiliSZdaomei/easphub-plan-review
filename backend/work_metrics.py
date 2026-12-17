"""Pure aggregations for material, rule, collaboration and release comparisons."""

from collections import Counter, defaultdict
from heapq import nlargest

from . import releases
from .material_capture import material_key
from .review_efficiency import stats, stamp, between
from .work_rounds import FINISHED

RETURNS = ("RETURNED", releases.SPLIT)


def base(rows):
    decided = [r for r in rows if r.status]
    return dict(
        lines=len(rows),
        decided=len(decided),
        ended=sum(r.state in FINISHED for r in rows),
        returns=sum(r.returned for r in rows),
        exceptions=sum(r.status == "EXCEPTION_APPROVED" for r in rows),
        revised=sum(r.edits > 1 for r in rows),
        active=stats(r.active for r in rows),
    )


def issues(rows):
    counts = Counter()
    for r in rows:
        if r.missing is not None:
            counts["covered"] += 1
            counts["missing"] += r.missing
        if r.status:
            counts["trials"] += r.trial is not None
            if r.signals != ["clear"] and r.edits:
                counts["alertDecisions"] += 1
                counts["direct"] += r.edits == 1 and r.status in releases.APPROVED
        if r.initial:
            original, suggestion, warned = r.initial
            if suggestion is not None and suggestion != original[0] and None not in (original[0], r.qty[0]):
                counts["suggestions"] += 1
                counts["adopted"] += suggestion == r.qty[0]
                counts["adjusted"] += r.qty[0] not in (original[0], suggestion)
            if warned and None not in (*original, *r.qty):
                counts["alerted"] += 1
                counts["changed"] += r.qty != original
        if r.returned and r.next:
            if r.next.state in FINISHED:
                counts["rechecked"] += 1
                counts["repeated"] += r.next.returned
            if r.trial is not None:
                # Earlier records supplied the proposed sea quantity alone.
                modes = r.trial if isinstance(r.trial, (tuple, list)) else (r.trial, None)
                pairs = [(value, actual) for value, actual in zip(modes, r.next.qty) if value is not None]
                if pairs and all(actual is not None for _, actual in pairs):
                    counts["trialPairs"] += 1
                    counts["trialAdopted"] += all(value == actual for value, actual in pairs)
    return dict(**base(rows), **counts)


def collaboration(rows, rounds):
    plans = defaultdict(list)
    for rd, state, closed in rounds:
        plans[rd.batch].append((rd, state, closed))
    counts = Counter()
    finished = {}
    for batch, chain in plans.items():
        first, first_state, _ = chain[0]
        last, last_state, end = chain[-1]
        if first.seq == 1 and first_state in FINISHED:
            counts["first"] += 1
            counts["passed"] += first_state == "APPROVED"
        if last_state in ("APPROVED", "REJECTED"):
            finished[batch] = stamp(end)
            if first.seq == 1 and len(chain) == last.seq:
                counts["complete"] += 1
                counts["roundsBack"] += sum(state in RETURNS for _, state, _ in chain)
        for (rd, state, _), (later, outcome, _) in zip(chain, chain[1:]):
            if state in RETURNS and later.seq == rd.seq + 1 and outcome in FINISHED:
                counts["fixed"] += 1
                counts["resolved"] += outcome == "APPROVED"
    reasons = Counter()
    lead = []
    for r in rows:
        if r.returned:
            counts["notes"] += r.note
            reasons[r.reason or "unspecified"] += 1
            if r.next:
                if None not in (*r.qty, *r.next.qty):
                    counts["paired"] += 1
                    counts["unchanged"] += r.qty == r.next.qty and r.explanation == r.next.explanation
                    counts["explanationOnly"] += r.qty == r.next.qty and r.explanation != r.next.explanation
                if r.reason and r.next.state in FINISHED and (not r.next.returned or r.next.reason):
                    counts["comparable"] += 1
                    counts["same"] += r.next.returned and r.reason == r.next.reason
        if r.released:
            counts["released"] += 1
            if r.state == releases.SPLIT:
                counts["early"] += 1
                seconds = between(stamp(r.closed), finished.get(r.rd.batch))
                if seconds is not None:
                    lead.append(seconds)
    return dict(
        **base(rows),
        **counts,
        reasons=reasons.most_common(10),
        lead=stats(lead),
        hours=round(sum(lead) / 3600, 2),
    )


def outcome(rows):
    active = [r.observation for r in rows if r.observation]
    return dict(
        lines=len(rows),
        observed=len(active),
        sales=sum(a.sales for a in active),
        stock=sum(a.stock for a in active),
        demand=sum(a.demand for a in active),
        filled=sum(a.filled for a in active),
        days=sum((a.end - a.start).days + 1 for a in active),
    )


def evidence(rows):
    # Surface the most useful source lines while keeping the report bounded.
    picks = nlargest(
        5,
        rows,
        key=lambda r: (
            r.returned,
            r.edits > 1,
            r.status == "EXCEPTION_APPROVED",
            r.edits,
            r.active or 0,
            r.rd.as_of,
        ),
    )
    return [dict(**r.locate(), edits=r.edits, status=r.status, returned=r.returned) for r in picks]


def examples(rows):
    materials = defaultdict(list)
    for r in rows:
        materials[(r.rd.warehouse, material_key(r.code))].append(r)
    # Rank the candidates first. Full distributions are only shown for the two top tens.
    hard, back = [], []
    for group in materials.values():
        edits = returns = measured = 0
        elapsed = 0
        for record in group:
            edits += max(0, record.edits - 1)
            returns += record.returned
            if record.active is not None:
                measured += 1
                elapsed += record.active
        if edits or measured:
            hard.append(((edits, round(elapsed / measured, 3) if measured else 0), group))
        if returns:
            back.append((returns, group))

    def top(candidates):
        for _, group in nlargest(10, candidates, key=lambda pair: pair[0]):
            pick = max(group, key=lambda r: (r.edits, r.active or 0, r.rd.seq))
            yield dict(**pick.locate(), **base(group), edits=sum(max(0, r.edits - 1) for r in group))

    return dict(hard=list(top(hard)), frequent=list(top(back)))
