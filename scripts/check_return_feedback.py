"""Count feedback visible on specified plans. No row text, personal data or writes."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.db import Batch, SessionLocal, Version, begin_report_snapshot
from backend.return_feedback import project_rows, review_note


def inspect_plan(db, number, seq=None):
    batch = db.scalar(select(Batch).where(Batch.number == number))
    if not batch:
        return None
    target = Version.seq == seq if seq is not None else Version.id == batch.current_id
    version = db.scalar(select(Version).where(Version.batch_id == batch.id, target))
    if not version:
        return None
    rows = project_rows(db, version, version.items)
    feedback = [row["return_feedback"] for row in rows if row.get("return_feedback")]
    return {
        "batch": number, "seq": version.seq, "state": version.state, "revision": version.revision,
        "rows": len(rows), "history": len(feedback),
        "sources": dict(Counter(f"V{f['seq']}" for f in feedback)),
        "read_from_ancestors": sum("return_feedback" not in raw and bool(row.get("return_feedback"))
                                   for raw, row in zip(version.items, rows)),
        "visible_notes": sum(bool(review_note(row)) for row in rows),
        "current_decisions": sum(bool(row.get("decision")) for row in rows),
        "change_requests": sum(bool(row.get("return_requested")) for row in rows),
    }


def main():
    parser = argparse.ArgumentParser(description="只读核对计划的退回意见来源与数量")
    parser.add_argument("numbers", nargs="+", help="计划编号，可指定多个")
    parser.add_argument("--seq", type=int, help="指定版本序号，默认查询当前版")
    args = parser.parse_args()
    missing = False
    with SessionLocal() as db:
        begin_report_snapshot(db)
        for number in dict.fromkeys(args.numbers):
            result = inspect_plan(db, number, args.seq)
            if result is None:
                result = {"batch": number, "error": "plan or version not found"}
                missing = True
            print(json.dumps(result, ensure_ascii=False))
    return int(missing)


if __name__ == "__main__":
    raise SystemExit(main())
