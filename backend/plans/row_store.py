"""Persist a fixed set of row changes, keeping version counts and revision in sync."""

import json

from sqlalchemy import func
from sqlalchemy.orm.attributes import set_committed_value

from ..db import Version
from ..exceptions import demand
from .counts import review_counts, summary


def _store_row_updates(db, version, rows, positions, *, decisions):
    # These edits replace rows at existing positions, never add, remove or reorder.
    state = "IN_REVIEW" if decisions else version.state
    # Keep below the JSON function argument limit on older supported SQLite builds.
    if len(rows) < 128 or len(positions) > 48 or db.get_bind().dialect.name not in ("sqlite", "mysql"):
        version.items = rows
        version.state = state
        return
    table = Version.__table__
    args = []
    for pos in positions:
        value = rows[pos]["decision"] if decisions else rows[pos]
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        path = f"$[{pos}].decision" if decisions else f"$[{pos}]"
        args.extend([path, func.json_extract(encoded, "$")])
    counts = review_counts(version, rows, positions) if decisions else summary(rows)
    revision = version.revision + 1
    result = db.execute(
        table.update()
        .where(table.c.id == version.id, table.c.revision == version.revision)
        .values(
            items=func.json_set(table.c["items"], *args), row_counts=counts, state=state, revision=revision
        )
    )
    demand(result.rowcount == 1, "计划已更新，请刷新后重试", 409)
    # The undo stack and response need the same state as the conditional update.
    for key, value in (("items", rows), ("row_counts", counts), ("state", state), ("revision", revision)):
        set_committed_value(version, key, value)
