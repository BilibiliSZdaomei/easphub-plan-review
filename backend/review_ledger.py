"""Public review ledger and export."""

from datetime import datetime, timezone
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from .audit_identity import actor_label
from .ledger_query import ACTIONS as ACTIONS
from .ledger_query import STATUS as STATUS
from .ledger_query import at_handoff as at_handoff
from .ledger_query import capture_handoff as capture_handoff
from .ledger_query import has_tied_events as has_tied_events
from .ledger_query import lines as lines
from .ledger_query import list_page as list_page
from .ledger_query import progress as progress
from .ledger_query import reviewer_totals as reviewer_totals
from .ledger_query import status_groups as status_groups
from .ledger_query import transfers as transfers


def workbook(db, batch, version, handoff="", lang="zh-CN"):
    en = lang == "en"

    def t(zh, english):
        return english if en else zh

    def label(status):
        return STATUS.get(status, (status, status))[int(en)] if status else None

    def utc(value):
        if not value:
            return None
        try:
            dt = datetime.fromisoformat(value)
            return (dt.astimezone(timezone.utc) if dt.tzinfo else dt).replace(tzinfo=None)
        except (ValueError, TypeError):
            return str(value)

    book = Workbook(write_only=True)

    def append(ws, values, header=False):
        cells = []
        for value in values:
            if isinstance(value, str):
                value = ILLEGAL_CHARACTERS_RE.sub("", value)
            cell = WriteOnlyCell(ws, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
            if isinstance(value, datetime):
                cell.number_format = "yyyy-mm-dd hh:mm:ss"
            if header:
                cell.font = Font(color="FFFFFF", bold=True)
                cell.fill = PatternFill("solid", fgColor="3265A6")
            cells.append(cell)
        ws.append(cells)

    def sheet(title, cols, widths):
        ws = book.create_sheet(title)
        ws.freeze_panes = "A2"
        for n, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(n)].width = width
        append(ws, cols, True)
        return ws

    rows, counts, frozen = lines(db, batch, version, handoff)
    scope = t("本版当前状态", "Current version state") if not frozen else t("转交时状态", "At handoff")
    overview = sheet(t("记录范围", "Report scope"), [t("项目", "Field"), t("内容", "Value")], [23, 64])
    for key, value in [
        (t("计划编号", "Plan number"), batch.number),
        (t("计划名称", "Plan"), batch.title),
        (t("版本", "Version"), version.seq),
        (t("范围", "Scope"), scope),
        (t("转交时间（UTC）", "Handoff time (UTC)"), utc(frozen.created_at) if frozen else None),
        (t("已审", "Reviewed"), counts["reviewed"]),
        (t("待审", "Pending"), counts["pending"]),
    ]:
        append(overview, [key, value])
    cols = [
        t("物料号", "Material number"),
        t("物料名称", "Material name"),
        t("复审决定", "Review decision"),
        t("复审员", "Reviewer"),
        t("审核时间（UTC）", "Reviewed at (UTC)"),
        t("备注", "Note"),
    ]
    detail = sheet(t("逐行复审", "Line reviews"), cols, [22, 36, 22, 32, 25, 50])
    for r in rows:
        signer = actor_label(r["reviewer"], "REVIEWER", lang) if r["status"] != "PENDING" else None
        append(detail, [r["code"], r["name"], label(r["status"]), signer, utc(r["at"]), r["note"]])
    detail.auto_filter.ref = f"A1:F{len(rows) + 1}"
    team = sheet(
        t("复审员统计", "Reviewer totals"),
        [
            t("复审员", "Reviewer"),
            t("已审", "Reviewed"),
            t("批准", "Approved"),
            t("例外批准", "Exception approved"),
            t("不批准", "Rejected"),
            t("退回修改", "Changes requested"),
        ],
        [32, 14, 14, 18, 14, 20],
    )
    for g in reviewer_totals(rows):
        append(
            team,
            [
                actor_label(g["name"], "REVIEWER", lang),
                g["reviewed"],
                g["APPROVED"],
                g["EXCEPTION_APPROVED"],
                g["REJECTED"],
                g["RETURNED"],
            ],
        )
    handoffs = sheet(
        t("转交记录", "Handoffs"),
        [
            t("转交时间（UTC）", "Handoff at (UTC)"),
            t("转出人", "From"),
            t("接手人", "To"),
            t("总行数", "Total"),
            t("已审", "Reviewed"),
            t("待审", "Pending"),
            t("批准", "Approved"),
            t("例外批准", "Exception approved"),
            t("不批准", "Rejected"),
            t("退回修改", "Changes requested"),
        ],
        [25, 32, 32, 13, 13, 13, 13, 18, 15, 20],
    )
    for h in reversed(transfers(db, batch, version)):
        if frozen and not at_handoff(h["at"], h["id"], frozen):
            continue
        c = h["progress"] or {}
        append(
            handoffs,
            [
                utc(h["at"]),
                actor_label(h["sender"], "REVIEWER", lang),
                actor_label(h["recipient"], "REVIEWER", lang),
                *(
                    c.get(k)
                    for k in ("total", "reviewed", "pending", "approved", "exception", "rejected", "returned")
                ),
            ],
        )
    from .material_trail_workbook import activity_title, append_report_sheets

    legacy = append_report_sheets(book, db, batch, version, handoff=handoff, lang=lang)
    book.active = book.sheetnames.index(activity_title(lang))
    if legacy:
        append(
            overview,
            [
                t("历史记录范围", "Legacy coverage"),
                t(
                    "旧版仅展示当时留存的字段。",
                    "Older operations show only the fields recorded at the time.",
                ),
            ],
        )
    if has_tied_events(db, batch, version, frozen):
        append(
            overview,
            [
                t("交接截止口径", "Handoff boundary"),
                t(
                    "其他同一时刻的记录先后不明，未列入本次交接。",
                    "Other events with the same timestamp were excluded because their order is unknown.",
                ),
            ],
        )
    output = BytesIO()
    book.save(output)
    return output.getvalue()
