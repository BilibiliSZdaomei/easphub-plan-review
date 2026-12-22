"""Version, pending and released totals, independent of table paging."""
from collections import Counter
from .transport import transport_quantities, valuation_date
from decimal import Decimal
from itertools import groupby

from . import plan_values
from .db import Rule
from .governance import effective_input
from .numbers import serial
from .part_volumes import material_key, volumes_as_of
from .releases import release_rows
from .table_query import with_material_matches

MISSING_PAGE_SIZE = 10
SPECIAL_GROUPS = ('maintenance', 'manual', 'small', 'dangerous', 'no_stock')


def overview(db, batch, version, scope, missing_page=0):
    if scope == 'released':
        groups = ((rd, [row for _, row in entries]) for rd, entries in
                  groupby(release_rows(db, batch, through_seq=version.seq), key=lambda pair: pair[0]))
    elif scope == 'pending':
        # A line decision is not a release. A split creates a new draft containing
        # only the returned lines, whose saved quantities can change independently.
        active = (batch.current_id == version.id
                  and batch.state in ('DRAFT', 'RETURNED', 'SUBMITTED', 'IN_REVIEW')
                  and version.state in ('DRAFT', 'SUBMITTED', 'IN_REVIEW'))
        groups = [(version, version.items)] if active else []
    elif scope == 'plan':
        groups = [(version, version.items)]
    else:
        raise ValueError('Unknown overview scope')

    line_count = missing_count = invalid_count = 0
    missing, missing_prices = [], []
    offset = (missing_page - 1) * MISSING_PAGE_SIZE
    abc = {'material_abc': Counter(), 'local_abc': Counter()}
    abc_cm3 = {field: Counter() for field in abc}
    abc_unknown = {field: set() for field in abc}
    specials = Counter()
    special_cm3 = Counter()
    special_unknown = set()
    dates = set()
    quantities = [Counter(), Counter()]
    unknown_units = [set(), set()]
    volumes = [Decimal(0), Decimal(0)]
    unmeasured = [False, False]
    template = plan_values.template_volumes()
    values = [Decimal(0), Decimal(0)]
    eur_values = [Decimal(0), Decimal(0)]
    unpriced = [False, False]
    price_matches = 0
    known_prices = [False, False]
    for rd, rows in groups:
        if not rows:
            continue
        as_of = valuation_date(rd)
        lookup = {} if template else volumes_as_of(db, (r['input'].get('material_code') for r in rows), as_of)
        package = db.get(Rule, rd.rule_id).package
        catalog = plan_values.reference(db, package.get('v4_source'))
        for row in rows:
            line_count += 1
            item = effective_input(row)
            code = item.get('material_code') or ''
            price, cm3 = plan_values.row_values(row, catalog)
            euro_price = plan_values.euro_price(row, price)
            if price is not None:
                price_matches += 1
            elif missing_page and offset <= line_count - price_matches - 1 < offset + MISSING_PAGE_SIZE:
                missing_prices.append({'version_id': rd.id, 'code': code, 'name': item.get('material_name') or '',
                                       'as_of': as_of.isoformat()})
            if not template:
                matched = lookup.get(material_key(code))
                cm3 = matched[0] if matched else None
                if matched:
                    dates.add(matched[1])
            if cm3 is None:
                if missing_page and offset <= missing_count < offset + MISSING_PAGE_SIZE:
                    missing.append({'version_id': rd.id, 'code': code, 'name': item.get('material_name') or '',
                                    'as_of': as_of.isoformat()})
                missing_count += 1
            amounts = transport_quantities(item)
            unit = str(item.get('uom') or 'PCS').strip().upper()
            unit = 'pcs' if unit in ('', 'PCS', 'EA') else unit
            incomplete_row = None in amounts or (cm3 is None and any(amounts))
            if None in amounts:
                invalid_count += 1
            row_cm3 = Decimal(0)
            for i, qty in enumerate(amounts):
                if qty is None:
                    unknown_units[i].add(unit)
                    unmeasured[i] = unpriced[i] = True
                else:
                    quantities[i][unit] += qty
                    if price is not None:
                        values[i] += qty * price
                        eur_values[i] += qty * euro_price
                        known_prices[i] |= bool(qty)
                    elif qty:
                        unpriced[i] = True
                    if cm3 is not None:
                        volume = qty * cm3
                        volumes[i] += volume
                        row_cm3 += volume
                    elif qty:
                        unmeasured[i] = True
            for field, counts in abc.items():
                label = str(item.get(field) or '').strip().upper()
                counts[label] += 1
                abc_cm3[field][label] += row_cm3
                if incomplete_row:
                    abc_unknown[field].add(label)
            result = with_material_matches(row, package)['result']
            override = result.get('override')
            hits = result.get('matched_keywords') or {}
            applied = {override} if override else {key for key, words in hits.items() if words}
            for group in applied.intersection(SPECIAL_GROUPS):
                specials[group] += 1
                special_cm3[group] += row_cm3
                if incomplete_row:
                    special_unknown.add(group)

    def cubic_metres(amount, incomplete):
        return None if not amount and incomplete else serial(amount / 1_000_000)

    def single_quantity(index):
        # The legacy scalar has no unit. Only sum quantities with compatible units.
        amounts = [v for v in quantities[index].values() if v]
        return None if unknown_units[index] or len(amounts) > 1 else serial(sum(amounts))

    def amounts_by_currency(currency, totals):
        return {
            'sea_' + currency: None if unpriced[0] and not known_prices[0] else serial(totals[0]),
            'air_' + currency: None if unpriced[1] and not known_prices[1] else serial(totals[1]),
            'total_' + currency: None if any(unpriced) and not any(known_prices) else serial(sum(totals)),
        }

    return {
        'volume_source': 'template' if template else 'legacy',
        'missing_prices': missing_prices, 'price_matched': price_matches, 'partial_price': any(unpriced),
        **amounts_by_currency('usd', values), **amounts_by_currency('eur', eur_values),
        'rows': line_count, 'matched': line_count - missing_count, 'missing_count': missing_count,
        'missing': missing, 'missing_page_size': MISSING_PAGE_SIZE, 'invalid_qty_rows': invalid_count,
        'sea_qty': single_quantity(0),
        'air_qty': single_quantity(1),
        'freight_units': {
            mode: {unit: None if unit in unknown else serial(totals[unit]) for unit in sorted(totals.keys() | unknown)}
            for mode, totals, unknown in zip(('sea', 'air'), quantities, unknown_units)
        },
        'sea_m3': cubic_metres(volumes[0], unmeasured[0]), 'air_m3': cubic_metres(volumes[1], unmeasured[1]),
        'total_m3': cubic_metres(sum(volumes), any(unmeasured)), 'partial_volume': any(unmeasured),
        'abc': abc, 'special': specials,
        'abc_m3': {field:{k:cubic_metres(v,k in abc_unknown[field]) for k,v in sums.items()} for field,sums in abc_cm3.items()},
        'special_m3': {k:cubic_metres(v,k in special_unknown) for k,v in special_cm3.items()},
        'source_from': min(dates).isoformat() if dates else None, 'source_to': max(dates).isoformat() if dates else None,
    }
