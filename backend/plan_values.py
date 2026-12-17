"""Plan valuation uses the same V4 evidence as the workbook, never a later DMS import."""
import os

from . import v4, v4_sources
from .part_volumes import positive_volume
from .numbers import serial


def template_volumes():
    # The former dated packaging ledger remains available for an explicit rollback.
    return os.environ.get("PLAN_REVIEW_VOLUME_SOURCE", "template") != "legacy"


def reference(db, digest=None):
    return v4_sources.reference(db, digest or v4_sources.SOURCE_1217)


def row_values(row, table):
    """Use saved values first. Uninitialised historical rows can use the installed template."""
    item = row["input"]
    frozen = row["result"].get("v4_basis") or {}
    fields = v4_sources.workbook_fields(item)
    default = table.get(v4_sources.sku(item.get("material_code")), ())
    pair = [frozen.get("fob_usd"), frozen.get("unit_cm3")]
    for index in (0, 1):
        if pair[index] is None:
            if index in fields:
                pair[index] = (item.get("v4_lookup") or (None, None))[index]
            elif default:
                pair[index] = default[index]
    price = v4.amount(pair[0])
    return price if price is not None and price >= 0 else None, positive_volume(pair[1])


def euro_price(row, usd):
    if usd is None:
        return None
    euro = v4.amount(row['input'].get('lookup_eur'))
    return euro if euro is not None else usd * v4_sources.EUR_PER_USD


def export_reference(rows, table):
    """Capture calculation caches separately from the two original reference sheets."""
    data = {}
    seen = set()
    for row in rows:
        code = str(row['input']['material_code']).strip()
        key = v4_sources.sku(code)
        if not key or key in seen:
            continue
        seen.add(key)
        price, volume = row_values(row, table)
        basis = row['result'].get('v4_basis') or {}
        air = basis.get('air_allowed') or row['result'].get('air_allowed')
        data[code] = [serial(price), serial(volume), air if air in ('是', '否') else None]
    return data


def template_source(source, rows, overrides=None):
    """Fallback for legacy sites with a lookup index but no original worksheets."""
    from types import SimpleNamespace
    if not rows and not overrides:
        return source
    table = v4_sources.unpack(source.payload) if source else {}
    changes = {}
    for code, values in export_reference(rows, table).items():
        key = v4_sources.sku(code)
        previous = table.get(key)
        if previous and values[1] is None and previous[1] == "0":
            values[1] = "0"
        if values != previous and (key in table or any(v is not None for v in values)):
            changes[key] = values
    for code, fields in (overrides or {}).items():
        key = v4_sources.sku(code)
        values = list(changes.get(key) or table.get(key) or [None, None])
        for col, value in fields.items():
            values[0 if col == "M" else 1] = value
        changes[key] = values
    if not changes:
        return source
    _, payload = v4_sources.pack({**table, **changes})
    return SimpleNamespace(payload=payload)
