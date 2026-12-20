"""Only aggregate matching quantities in the same warehouse and planning period."""
from collections import defaultdict
from decimal import Decimal
from sqlalchemy import select
from . import orders, releases
from .models import Batch, Version, OrderRound
from .numbers import serial
from .governance import effective_input
from .part_volumes import material_key
from .quantity_review import unit
from .transport import transport_quantities


def key(item):
    return material_key(item["material_code"]), unit(item)


def summary(db, batch, rows):
    wanted = {key(i): i for i in map(effective_input, rows) if transport_quantities(i) != (0, 0)}
    if not wanted:
        return []
    active = ("SUBMITTED", "IN_REVIEW")
    query = (select(Version.id, Version.state, Version.items, OrderRound.verified)
             .join(Batch, Batch.id == Version.batch_id)
             .outerjoin(OrderRound, OrderRound.version_id == Version.id)
             .where(Batch.warehouse == batch.warehouse, Batch.period == batch.period,
                    Batch.id != batch.id, Batch.state != "TRASHED",
                    (Version.state == releases.SPLIT) |
                    ((Version.id == Batch.current_id) & Version.state.in_((*active, "APPROVED")))))
    totals = defaultdict(lambda: {k: [Decimal(0), Decimal(0)] for k in ("submitted","released","ordered","pending")})
    uncertain = set()
    for vid, state, items, verified in db.execute(query):
        balances = None
        for row in items:
            item = effective_input(row)
            match = key(item)
            if match not in wanted or (state not in active and releases.status(row) not in releases.APPROVED):
                continue
            pair = transport_quantities(item)
            if pair == (0, 0):
                continue
            data = totals[match]
            if None in pair:
                uncertain.add(match)
                continue
            if state not in active and balances is None:
                balances = orders.balances(orders.entries(db, vid))
            for n, value in enumerate(pair):
                if state in active:
                    data["submitted"][n] += value
                else:
                    data["released"][n] += value
                    used = balances[row["id"]][n]
                    data["ordered"][n] += used
                    if verified:
                        data["pending"][n] += value - used
                    else:
                        uncertain.add(match)
    return [dict(code=wanted[k]["material_code"], unit=k[1], unverified=k in uncertain,
                 requested=[serial(q) if q is not None else None for q in transport_quantities(wanted[k])],
                 transit=wanted[k].get("in_transit_qty"), net=wanted[k].get("open_order_net_qty"),
                 **{field:[serial(x) for x in values] for field,values in totals[k].items()})
            for k in sorted(totals)]
