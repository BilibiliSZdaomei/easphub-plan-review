"""Pure material and decision totals, shared by reads, writes and schema upgrades."""

from collections import Counter

from ..exceptions import business_warnings
from ..rules import submission_issues


def summary(items):
    c = Counter(
        {
            "total": len(items),
            "WITHIN": 0,
            "BELOW": 0,
            "ABOVE": 0,
            "ERROR": 0,
            "PENDING": 0,
            "MANUAL": 0,
            "EXEMPT": 0,
            "attention": 0,
            "delay": 0,
            "unexplained": 0,
            "reviewed": 0,
            "air": 0,
            "return_requested": 0,
            "return_marked": 0,
            "rejected": 0,
        }
    )
    for row in items:
        r = row["result"]
        if r.get("basis_pending"):
            c["PENDING"] += 1
        if row["input"].get("reference_origin"):
            c["plan_reference"] += 1
        if r["data_status"] == "ERROR":
            c["ERROR"] += 1
        elif r["review_mode"] == "AUTO":
            c[r["quantity_status"]] += 1
        else:
            c[r["review_mode"]] += 1
        if r.get("delay_replenishment"):
            c["delay"] += 1
        if r.get("turnover_warning"):
            c["turnover"] += 1
        if business_warnings(row):
            c["attention"] += 1
        if submission_issues(row["input"], r):
            c["unexplained"] += 1
        if row.get("decision"):
            c["reviewed"] += 1
        decision = (row.get("decision") or {}).get("status")
        if decision in ("APPROVED", "BATCH_APPROVED"):
            c["review_approved"] += 1
        if decision == "EXCEPTION_APPROVED":
            c["review_exception"] += 1
        if decision == "RETURNED":
            c["return_marked"] += 1
        if decision == "REJECTED":
            c["rejected"] += 1
        if row.get("return_requested"):
            c["return_requested"] += 1
        if "AIR" in r["manual_flags"]:
            c["air"] += 1
    return dict(c)


def version_counts(version):
    return version.row_counts if version.row_counts is not None else summary(version.items)
