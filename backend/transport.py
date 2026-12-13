"""Transport quantities and the date used for volume lookup in every report."""
from datetime import date, datetime, timezone
from .governance import valid_amount


def valuation_date(version):
    stamp = version.submitted_at or version.finalized_at
    return date.fromisoformat(stamp[:10]) if stamp else datetime.now(timezone.utc).date()


def transport_quantities(item):
    raw = [str(item.get(k) if item.get(k) is not None else '').strip() for k in ('sea_plan_qty', 'air_plan_qty')]
    if not any(raw):
        return None, None
    return tuple(valid_amount(v) if '%' not in v else None for v in (s or '0' for s in raw))
