"""Tabular, versioned material history for independent and V3 workbooks."""

import json
from collections import Counter
from datetime import datetime, timezone
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from .activity_query import _criteria, _groups, event_summaries, field_label
from .audit_identity import actor_label
from .db import MaterialEvent, Version
from .ledger_query import ACTIONS, STATUS, has_tied_events
from .material_capture import handoff_snapshot, material_key
from .workbook_language import COPY

EXCEL_ROWS = 1_048_576
TEXT_CHUNK = 15_000  # Also fits Excel's 32,767 UTF-16-unit limit when all characters are non-BMP.
ACTION_NAMES = {
    **ACTIONS,
    "确认计划导入": "Import plan",
    "新建计划": "Create plan",
    "复制为新计划": "Copy plan",
    "修改计划": "Edit plan",
    "添加计划行": "Add lines",
    "删除计划行": "Remove lines",
    "切换计算依据": "Change calculation basis",
    "作废计划": "Void plan",
    "提交复审": "Submit for review",
    "创建导出": "Request export",
    "下载文件": "Download file",
}
OPERATIONS = {
    "added": ("新增", "Added"),
    "removed": ("移除", "Removed"),
    "updated": ("修改", "Updated"),
    "context": ("流程节点", "Workflow step"),
    "submitted_values": ("提交的字段值", "Submitted field values"),
    "snapshot": ("交接时状态", "At handoff"),
}
BUSINESS_LABELS = {
    "input.material_code": ("物料号", "Material number"),
    "input.material_name": ("备件描述", "Material description"),
    "input.sea_plan_qty": ("海运计划", "Sea freight plan"),
    "input.air_plan_qty": ("空运计划", "Air freight plan"),
    "result.future_qty": ("未来库存", "Projected stock"),
    "decision.status": ("复审决定", "Review decision"),
    "decision.reason": ("复审备注", "Review note"),
    "return_reason": ("退回原因", "Reason for return"),
    "decision.reviewer_name": ("复审员", "Reviewer"),
    "decision.reviewed_at": ("复审时间", "Reviewed at"),
}


def business_header(key, en):
    if key in BUSINESS_LABELS:
        return BUSINESS_LABELS[key][en]
    label = field_label(key)
    if not en:
        return label
    meaning = COPY["headers"].get(label)
    if meaning:
        return meaning
    section, _, name = key.partition(".")
    if section == "effective":
        return "Effective " + name.replace("_", " ")
    return (name or section).replace("_", " ").capitalize()


def _value(value):
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub(lambda m: f"\\u{ord(m[0]):04x}", value)
    return value


def _utc(value):
    try:
        dt = datetime.fromisoformat(value)
        return (dt.astimezone(timezone.utc) if dt.tzinfo else dt).replace(tzinfo=None)
    except (TypeError, ValueError):
        return value


class Pages:
    """Write-only and ordinary openpyxl books. Repeat identifiers for every continuation."""

    def __init__(self, book, title, headers, widths, en, *, segment=True):
        self.book, self.title = book, title
        self.segment = segment
        self.headers = [*headers, "Segment" if en else "分段"] if segment else headers
        self.widths = widths
        self.index = 0
        self.new_sheet()

    def new_sheet(self):
        if self.index:
            self.finish()
        self.index += 1
        name = self.title if self.index == 1 else f"{self.title} {self.index}"
        self.ws = self.book.create_sheet(name)
        self.ws.freeze_panes = "A2"
        for n, width in enumerate(self.widths, 1):
            self.ws.column_dimensions[get_column_letter(n)].width = width
        self.write(self.headers, header=True)
        self.num_rows = 1

    def write(self, values, header=False):
        cells = []
        for value in values:
            cell = WriteOnlyCell(self.ws, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
            if isinstance(value, datetime):
                cell.number_format = "yyyy-mm-dd hh:mm:ss"
            if header:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="3265A6")
            cells.append(cell)
        self.ws.append(cells)

    def add(self, ids, values):
        ids = [_value(v) for v in ids]
        values = [_value(v) for v in values]
        if not self.segment:
            # One row per operation in the summary. Full strings remain available in the evidence sheets.
            self.add_row(
                [
                    v[: TEXT_CHUNK - 1] + "…" if isinstance(v, str) and len(v) > TEXT_CHUNK else v
                    for v in ids + values
                ]
            )
            return
        # All user-entered strings, including descriptions and notes, can exceed a cell's capacity.
        pieces = [
            (
                [v[k : k + TEXT_CHUNK] for k in range(0, len(v), TEXT_CHUNK)]
                if isinstance(v, str) and len(v) > TEXT_CHUNK
                else [v]
            )
            for v in ids + values
        ]
        length = max(map(len, pieces))
        for k in range(length):
            row = [
                part[k] if k < len(part) else (part[0] if n < len(ids) and len(part) == 1 else None)
                for n, part in enumerate(pieces)
            ]
            self.add_row(row + [f"{k + 1}/{length}" if length > 1 else None])

    def add_row(self, row):
        if self.num_rows >= EXCEL_ROWS:
            self.new_sheet()
        self.write(row)
        self.num_rows += 1

    def finish(self):
        self.ws.auto_filter.ref = f"A1:{get_column_letter(len(self.headers))}{self.num_rows}"


def activity_title(lang):
    return "Review activity" if lang == "en" else "操作流水"


def _summary(book, db, batch, version, lang, codes, until):
    en = lang == "en"
    locale = "en" if en else "zh-CN"
    headers = (
        [
            "Time (UTC)",
            "Actor",
            "Action",
            "Affected lines",
            "Material number",
            "Result",
            "Transferred to",
            "Note preview",
            "Export scope",
            "Version",
            "Plan number",
            "Event ID",
        ]
        if en
        else [
            "操作时间（UTC）",
            "操作人",
            "操作",
            "涉及行数",
            "物料号",
            "操作结果",
            "接手人",
            "备注摘要",
            "导出范围",
            "版本",
            "计划编号",
            "事件编号",
        ]
    )
    sheet = Pages(
        book,
        activity_title(lang),
        headers,
        [24, 32, 22, 15, 22, 20, 32, 55, 16, 10, 25, 36],
        en,
        segment=False,
    )
    for event in event_summaries(db, batch, version, until, codes=codes):
        action = event["action"]
        result = event["outcome"] or event["status"]
        export_scope = {True: ("筛选结果", "Filtered lines"), False: ("整单", "Whole plan")}.get(
            event.get("filtered")
        )
        note = event["note"] or ""
        if len(note) > 240:
            note = note[:239] + "…"
        sheet.add(
            [
                _utc(event["at"]),
                event["actor_display"][locale],
                ACTION_NAMES.get(action, action) if en else action,
            ],
            [
                event["affected_count"],
                event["material_code"],
                STATUS.get(result, (result, result))[en],
                (event.get("recipient_display") or {}).get(locale),
                note,
                export_scope[en] if export_scope else None,
                event["version_no"],
                batch.number,
                event["event_id"],
            ],
        )
    sheet.finish()


def _activity(book, db, batch, version, lang, codes, until):
    en = lang == "en"
    _summary(book, db, batch, version, lang, codes, until)
    names = (
        [
            "Event ID",
            "Plan number",
            "Version",
            "Time (UTC)",
            "Actor",
            "Actor ID",
            "Action",
            "Scope",
            "Material number",
            "Description",
            "Line ID",
            "Change",
            "Decision",
            "Plan outcome",
            "Transferred to",
            "Note",
            "Field",
            "Before",
            "After",
            "Evidence",
        ]
        if en
        else [
            "事件编号",
            "计划编号",
            "版本",
            "操作时间（UTC）",
            "操作人",
            "操作人标识",
            "操作",
            "范围",
            "物料号",
            "物料名称",
            "行标识",
            "变动类型",
            "复审决定",
            "整单结果",
            "接手人",
            "备注",
            "字段",
            "修改前",
            "修改后",
            "记录来源",
        ]
    )
    sheet = Pages(
        book,
        "Material history" if en else "物料操作记录",
        names,
        [34, 25, 10, 23, 32, 24, 20, 13, 22, 32, 32, 18, 18, 18, 32, 42, 32, 45, 45, 20, 10],
        en,
    )
    partial = False
    for _, legacy, fetch in _groups(db, batch, version, until, codes=codes):
        partial |= legacy
        for item in fetch(0, None):
            op = item["operation"]
            operation = OPERATIONS.get(op, (op, op))[en]
            if item["source_operation"] and item["source_operation"] != op:
                operation += " · " + item["source_operation"]
            status = STATUS.get(item["status"], (item["status"], item["status"]))[en]
            action = ACTION_NAMES.get(item["action"], item["action"]) if en else item["action"]
            scope = item["scope"] if en else ("物料" if item["scope"] == "material" else "整单")
            actor = item["actor_display"]["en" if en else "zh-CN"]
            recipient = (
                actor_label(item["recipient"], "REVIEWER", lang) if item["action"] == "转交复审" else None
            )
            ids = [
                item["event_id"],
                batch.number,
                item["version_no"],
                _utc(item["at"]),
                actor,
                item["actor_id"],
                action,
                scope,
                item["material_code"],
                item["material_name"],
                item["row_id"],
                operation,
                status,
                STATUS.get(item["outcome"], (item["outcome"], item["outcome"]))[en],
                recipient,
            ]
            evidence = (
                ("Legacy log" if en else "旧版留存") if legacy else ("Event snapshot" if en else "操作时记录")
            )
            changes = item["changes"]
            if op in ("added", "removed"):
                # A full import often has >100 columns per line. Keep the complete original record
                # together; subsequent edits have a filterable before/after row per changed field.
                changes = [
                    {
                        "field": "row",
                        "label": "完整物料行",
                        "before": {v["field"]: v["before"] for v in changes} if op == "removed" else None,
                        "after": {v["field"]: v["after"] for v in changes} if op == "added" else None,
                    }
                ]
            if not changes:
                sheet.add(ids, [item["note"], None, None, None, evidence])
            for change in changes:
                missing = "Not recorded" if en else "未记录"
                key = change["field"]
                label = key if en else change["label"]
                sheet.add(
                    ids,
                    [
                        item["note"],
                        label,
                        change["before"] if change.get("before_known", True) else missing,
                        change["after"] if change.get("after_known", True) else missing,
                        evidence,
                    ],
                )
    sheet.finish()
    return partial


def append_activity_sheets(book, db, batch, version, lang="zh-CN", codes=None, handoff="", until=None):
    _, until = _criteria(db, batch, version, handoff, until)
    return _activity(book, db, batch, version, lang, codes, until)


def _business_fields(row):
    fields = {}
    for name, value in row.items():
        if name == "id":
            continue
        if name in ("input", "result", "decision") and isinstance(value, dict):
            fields.update((name + "." + k, v) for k, v in value.items())
        else:
            fields[name] = value
    governed = ((row.get("result") or {}).get("master_basis") or {}).get("values") or {}
    fields.update(("effective." + key, value) for key, value in governed.items())
    return fields


def _round_rows(db, batch, version, frozen, codes):
    wanted = {c.strip().casefold() for c in codes} if codes is not None else None
    query = (
        select(Version.id, Version.seq)
        .where(Version.batch_id == batch.id, Version.seq <= version.seq)
        .order_by(Version.seq)
    )
    for vid, seq in db.execute(query):
        if frozen and vid == frozen.version_id:
            if frozen.detail.get("material_trace"):
                q = select(MaterialEvent).where(MaterialEvent.audit_id == frozen.id)
                if wanted is not None:
                    q = q.where(MaterialEvent.material_key.in_({material_key(c) for c in wanted}))
                for entry in db.scalars(
                    q.order_by(MaterialEvent.code, MaterialEvent.row_id).execution_options(yield_per=64)
                ):
                    row = handoff_snapshot(entry)
                    if row is not None:
                        yield seq, row
            else:
                # A legacy handoff signed decisions, not the entire row. Only these actual fields are provable.
                known = frozen.detail.get("handoff_rows") or {}
                identifiers = {r["id"]: r["input"]["material_code"] for r in db.get(Version, vid).items}
                for row_id, signed in known.items():
                    code = identifiers.get(row_id, "")
                    if wanted is None or code.strip().casefold() in wanted:
                        yield (
                            seq,
                            {
                                "id": row_id,
                                "input": {"material_code": code},
                                "decision": {
                                    "status": signed[0],
                                    "reviewer_name": signed[1],
                                    "reviewed_at": signed[2],
                                    "reason": frozen.detail["handoff_notes"][signed[3]],
                                },
                            },
                        )
        else:
            for row in db.get(Version, vid).items:
                if wanted is None or row["input"]["material_code"].strip().casefold() in wanted:
                    yield seq, row


def append_report_sheets(book, db, batch, version, material_code="", handoff="", lang="zh-CN"):
    en = lang == "en"
    codes = {material_code} if material_code else None
    frozen, until = _criteria(db, batch, version, handoff, None)
    partial = _activity(book, db, batch, version, lang, codes, until)
    ordered = [
        "input.material_code",
        "input.material_name",
        "input.sea_plan_qty",
        "input.air_plan_qty",
        "result.future_qty",
        "decision.status",
        "decision.reason",
        "return_reason",
    ]
    fields = set()
    for _, row in _round_rows(db, batch, version, frozen, codes):
        fields.update(_business_fields(row))
    keys = ordered + sorted(fields.difference(ordered))
    titles = [business_header(k, en) for k in keys]
    duplicate = Counter(titles)
    cols = [f"{title} [{key}]" if duplicate[title] > 1 else title for key, title in zip(keys, titles)]
    prefix = ["Plan number", "Version", "Line ID"] if en else ["计划编号", "版本", "行标识"]
    sheet = Pages(
        book,
        "Version line data" if en else "各版物料数据",
        prefix + cols,
        [24, 10, 32] + [24] * len(cols) + [10],
        en,
    )
    for seq, row in _round_rows(db, batch, version, frozen, codes):
        values = _business_fields(row)
        sheet.add([batch.number, seq, row["id"]], [values.get(k) for k in keys])
    sheet.finish()
    return partial


def workbook(db, batch, version, material_code="", handoff="", lang="zh-CN"):
    en = lang == "en"
    book = Workbook(write_only=True)
    partial = append_report_sheets(book, db, batch, version, material_code, handoff, lang)
    scope = Pages(
        book,
        "Report scope" if en else "记录范围",
        ["Field", "Value"] if en else ["项目", "内容"],
        [25, 95, 12],
        en,
    )
    rows = [
        ("Plan number" if en else "计划编号", batch.number),
        ("Plan" if en else "计划名称", batch.title),
        ("Through version" if en else "截至版本", version.seq),
        ("Material number" if en else "物料号", material_code or ("All" if en else "全部")),
        ("Time zone" if en else "时间口径", "UTC"),
    ]
    if handoff:
        frozen, _ = _criteria(db, batch, version, handoff, None)
        rows.append(("Handoff cutoff (UTC)" if en else "截至交接时间（UTC）", _utc(frozen.created_at)))
        if has_tied_events(db, batch, version, frozen):
            rows.append(
                (
                    "Handoff boundary" if en else "交接截止口径",
                    "Other events at the same timestamp were excluded because their order is unknown."
                    if en
                    else "其他同一时刻的记录先后不明，未列入本次交接。",
                )
            )
    if partial:
        rows.append(
            (
                "Legacy history" if en else "历史记录范围",
                "Older operations include only recorded values. Some row identities, before-values and handoff fields were not saved."
                if en
                else "旧版仅展示当时留存的记录。部分物料关联、修改前数值及交接字段未记录。",
            )
        )
    for key, value in rows:
        scope.add([key], [value])
    scope.finish()
    output = BytesIO()
    book.save(output)
    return output.getvalue()
