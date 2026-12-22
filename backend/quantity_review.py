"""Read-only quantities for import, self-review and release. Never authorize a trial."""
from collections import Counter
from decimal import Decimal
from . import plan_values, v4, releases
from .db import Rule
from .governance import effective_input
from .numbers import serial
from .part_volumes import material_key, volumes_as_of
from .transport import transport_quantities, valuation_date


def unit(item):
    code = str(item.get('uom') or 'PCS').strip().upper()
    return 'pcs' if code in ('', 'EA', 'PCS') else code


def quantities(items):
    sums = {'sea': Counter(), 'air': Counter()}
    invalid = {'sea': set(), 'air': set()}
    errors = count = 0
    for item in items:
        count += 1
        u = unit(item)
        amounts = transport_quantities(item)
        errors += None in amounts
        for mode, amount in zip(sums, amounts):
            if amount is None:
                invalid[mode].add(u)
            else:
                sums[mode][u] += amount
    return dict(rows=count, invalid=errors, **{mode: {
        u: None if u in invalid[mode] else serial(total[u])
        for u in sorted(total.keys() | invalid[mode])} for mode, total in sums.items()})


def quantity_change(before, after):
    old, new = quantities(before), quantities(after)
    delta = {}
    for mode in ('sea','air'):
        delta[mode] = {}
        for key in sorted(old[mode].keys() | new[mode].keys()):
            a,b = old[mode].get(key,'0'),new[mode].get(key,'0')
            delta[mode][key] = None if None in (a,b) else serial(Decimal(b)-Decimal(a))
    return {'before':old,'after':new,'delta':delta}


def trial_diff(row):
    trials = v4.recorded_adjustments(row)
    if not any(t not in (None, '') for t in trials):
        return False
    declared = transport_quantities(effective_input(row))
    return any(t not in (None, '') and v4.amount(t) != d for t, d in zip(trials, declared))


def inverted(row):
    lo, hi = (v4.amount(row['result'].get(k)) for k in ('lower','upper'))
    return lo is not None and hi is not None and lo > hi


def decision_facts(rows):
    trials, conflicts, adopted, unexplained = [], [], 0, 0
    for r in rows:
        i = effective_input(r)
        if trial_diff(r):
            sea, air = v4.recorded_adjustments(r)
            trials.append({'code':i['material_code'], 'sea':i.get('sea_plan_qty'), 'air':i.get('air_plan_qty'),
                           'trial':sea, 'trial_air':air, 'unit':unit(i)})
        if inverted(r):
            conflicts.append(i['material_code'])
        if any((i.get('plan_source') or {}).get(k) for k in ('sea_column', 'air_column')):
            adopted += 1
        decision = r.get('decision') or {}
        if decision.get('status')=='EXCEPTION_APPROVED' and not (decision.get('reason') or decision.get('reason_code')):
            unexplained += 1
    return dict(trial_count=len(trials), trials=trials, conflict_count=len(conflicts),
                conflicts=conflicts, adopted=adopted, unexplained=unexplained)


def stage_quantities(db,version,rows):
    rows = list(rows)
    items = [effective_input(r) for r in rows]
    data = quantities(items)
    day = valuation_date(version)
    template = plan_values.template_volumes()
    if template:
        rule_id = getattr(version, 'rule_id', None)
        source = db.get(Rule, rule_id).package.get('v4_source') if rule_id else None
        lookup = plan_values.reference(db, source)
    else:
        lookup = volumes_as_of(db, (i['material_code'] for i in items), day)
    measured = matched = 0
    partial = False
    for row, i in zip(rows, items):
        cm3 = (plan_values.row_values(row, lookup)[1] if template
               else lookup.get(material_key(i['material_code']), (None,))[0])
        matched += cm3 is not None
        for amount in transport_quantities(i):
            if amount is None or (amount and cm3 is None):
                partial = True
            elif cm3 is not None:
                measured += amount*cm3
    return {**data,'matched':matched, 'partial':partial, 'as_of':day.isoformat(),
            'volume': None if not measured and partial else serial(Decimal(measured)/1_000_000)}


def trial_summary(row, amount, pack_cm3, air=None):
    if amount in (None, '') and air in (None, ''):
        return None
    i, result = effective_input(row), row['result']
    declared = v4.order_total(i)
    total = v4.order_total(i, amount, air)
    if declared is None or total is None:
        return None
    delta = total - declared
    future = v4.amount(result.get('future_qty'))
    pack = v4.amount(pack_cm3)
    projected = future + delta if future is not None else None
    lo,hi = (v4.amount(result.get(k)) for k in ('lower','upper'))
    gap = None
    if (None not in (lo,hi,projected) and lo<=hi and result.get('review_mode')=='AUTO'
            and result.get('data_status')!='ERROR'):
        gap = projected - min(max(projected,lo),hi)
    return {'future': serial(projected), 'gap':serial(gap),
            'volume_delta':serial(delta * pack / 1_000_000) if pack is not None else None}


def line_context(db,version,row,rule):
    item = effective_input(row)
    code = item['material_code']
    day = valuation_date(version)
    from .v4_sources import reference, resolved_digest, sku, source_checks, workbook_fields
    requested = rule.package.get('v4_source')
    table = reference(db, requested)
    source = resolved_digest(db, requested)
    frozen=row['result'].get('v4_basis') or {}
    pair=[frozen.get('fob_usd'),frozen.get('unit_cm3')]
    # Missing entries in a pinned source cannot be filled from a newer standard.
    price, cm3 = plan_values.row_values(row, table if requested else plan_values.reference(db))
    template = plan_values.template_volumes()
    pack_day = None
    if not template:
        cm3, pack_day = volumes_as_of(db, [code], day).get(material_key(code), (None, None))
    if workbook_fields(item):
        state, flags = 'workbook', item.get('lookup_checks')
    elif table and sku(code) in table and pair==table[sku(code)][:2]:
        state='matched'
        checks=source_checks(db,source)
        flags=checks.get(sku(code),[]) if checks is not None else None
    else:
        state=item.get('lookup_state') or ('unmatched' if table and sku(code) not in table else
                  'frozen' if any(x is not None for x in pair) else 'unloaded')
        flags=item.get('lookup_checks')
    sea, air = v4.recorded_adjustments(row)
    return {'trial':trial_summary(row,sea,cm3,air),
            'declared_total':serial(v4.order_total(item)),
            'suggested_total':serial(v4.order_total(item, sea, air)),
            'as_of':day.isoformat(), 'pack_cm3':serial(cm3), 'fob_usd':serial(price),
            'fob_eur':serial(plan_values.euro_price(row, price)),
            'volume_source':'template' if template else 'legacy',
            'pack_day':pack_day.isoformat() if pack_day else None, 'inverted':inverted(row),
            'price_source':state,'lookup_checks':flags,'source_hash':source[:12] if source and state=='matched' else '',
            'unit':unit(item), 'trial_diff':trial_diff(row)}


def release_overview(db,batch,version_id):
    # Same authorization iterator as the Excel export. Never sum a draft or line decisions alone.
    from itertools import groupby
    rounds, totals = [], []
    for version, group in groupby(releases.release_rows(db,batch,version_id),key=lambda pair:pair[0]):
        rows = [r for _,r in group]
        totals.extend(effective_input(r) for r in rows)
        rounds.append({'version':version.seq,'id':version.id,**stage_quantities(db,version,rows)})
    return {'rounds':rounds, 'total':quantities(totals)}
