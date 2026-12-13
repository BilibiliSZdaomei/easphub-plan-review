"""A typed Excel exchange with prefilled release references and optional results."""

from datetime import datetime
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException, Response
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from .exceptions import demand

COLUMNS = (
    "number",
    "seq",
    "warehouse",
    "code",
    "name",
    "release",
    "start",
    "end",
    "sales",
    "stock",
    "demand",
    "filled",
)
HEADERS = {
    "zh": (
        "计划编号",
        "版本",
        "仓库",
        "物料号",
        "物料名称",
        "放行日",
        "观察开始日",
        "观察结束日",
        "销量",
        "期末库存",
        "需求量",
        "满足量",
    ),
    "en": (
        "Plan",
        "Round",
        "Warehouse",
        "Material code",
        "Material",
        "Release date",
        "From",
        "To",
        "Sales",
        "Closing stock",
        "Demand",
        "Filled",
    ),
}


def sheet(rows, lang):
    book = Workbook()
    ws = book.active
    ws.title = "Observations"
    ws.freeze_panes = "E2"
    ws.append(HEADERS[lang])
    for index, width in enumerate((27, 9, 18, 24, 32, 17, 17, 17, 13, 18, 14, 14), 1):
        ws.column_dimensions[get_column_letter(index)].width = width
        c = ws.cell(1, index)
        c.fill = PatternFill("solid", fgColor="24568B" if index < 7 else "167962")
        c.font = Font(color="FFFFFF", bold=True)
    ws.row_dimensions[1].height = 23
    for pos, row in enumerate(rows, 2):
        ws.append([row.get(key) for key in COLUMNS])
        for c in ws[pos]:
            if isinstance(c.value, str):
                c.data_type = "s"
            if c.column in (7, 8):
                c.number_format = "yyyy-mm-dd"
    ws.auto_filter.ref = ws.dimensions
    stream = BytesIO()
    book.save(stream)
    return Response(
        stream.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="release-observations.xlsx"'},
    )


def read_sheet(file):
    data = file.file.read(8_000_001)
    demand(len(data) <= 8_000_000, "文件过大，请分批导入")
    try:
        with ZipFile(BytesIO(data)) as archive:
            demand(sum(f.file_size for f in archive.infolist()) <= 60_000_000, "工作簿内容过大，请分批导入")
        book = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        try:
            rows = book.active.iter_rows(values_only=True, max_col=len(COLUMNS))
            demand(next(rows, None) in HEADERS.values(), "请使用放行跟踪模板，保留原表头")
            for i, values in enumerate(rows, 2):
                if all(x is None for x in values[6:]):
                    continue
                item = dict(zip(COLUMNS, values))
                del item["name"], item["release"]
                for key in ("start", "end"):
                    if isinstance(item[key], datetime):
                        item[key] = item[key].date()
                yield i, item
        finally:
            book.close()
    except (BadZipFile, ValueError, KeyError, IndexError, OSError) as exc:
        raise HTTPException(422, "请上传有效的放行跟踪 Excel 文件") from exc
