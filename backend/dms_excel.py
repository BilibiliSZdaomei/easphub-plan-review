"""Read a single DMS sheet, preserving text codes and Excel zero masks."""
from contextlib import contextmanager
from datetime import date, datetime, time
from decimal import Decimal
from io import StringIO
import re
from struct import error as StructError
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
import xlrd
from xlrd.compdoc import CompDocError

from .numbers import serial

MAX_COLUMNS = 150
HEADER_ROWS = 30
IDENTIFIERS = {"物料编码", "销售组织", "当地物料编码", "新件编码", "供应商代码", "海关编码", "HS编码", "NCM代码"}


def cell_text(value, fmt, field, line):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (datetime, date, time)):
        if field in IDENTIFIERS:
            raise ValueError(f"第 {line} 行「{field}」被 Excel 保存为日期，请核实原编码并以文本保存")
        if isinstance(value, datetime):
            return value.date().isoformat() if value.time() == time.min else value.isoformat(" ")
        return value.isoformat()
    if isinstance(value, (int, float)):
        number = Decimal(str(value))
        if field in IDENTIFIERS:
            if number.adjusted() >= 15 or number != number.to_integral_value():
                raise ValueError(f"第 {line} 行「{field}」可能已丢失精度，请核实原编码并以文本保存")
            mask = (fmt or "").split(";", 1)[0]
            if re.fullmatch(r"0{1,255}", mask):
                return str(int(number)).zfill(len(mask))
        return serial(number)
    return str(value).strip()


def xlsx_rows(sheet):
    # Exporters can leave a stale worksheet dimension or style thousands of empty columns.
    sheet.reset_dimensions()
    for i, cells in enumerate(sheet.iter_rows(), 1):
        yield i, cells


def xlsx_cell(cell, field, line):
    if cell.data_type == "e":
        raise ValueError(f"第 {line} 行「{field}」包含 Excel 错误值，请核对后再导入")
    return cell_text(cell.value, cell.number_format if field in IDENTIFIERS else None, field, line)


def xls_cell(book, cell, field, line):
    if cell.ctype == xlrd.XL_CELL_ERROR:
        raise ValueError(f"第 {line} 行「{field}」包含 Excel 错误值，请核对后再导入")
    if cell.ctype == xlrd.XL_CELL_DATE:
        value = xlrd.xldate_as_datetime(cell.value, book.datemode)
    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
        value = bool(cell.value)
    else:
        value = cell.value
    fmt = None
    if field in IDENTIFIERS and cell.xf_index is not None:
        style = book.format_map.get(book.xf_list[cell.xf_index].format_key)
        fmt = style.format_str if style else None
    return cell_text(value, fmt, field, line)


@contextmanager
def workbook(stream, suffix):
    if suffix == ".xlsx":
        with ZipFile(stream) as archive:
            members = archive.infolist()
            if len(members) > 5000 or sum(m.file_size for m in members) > 512 * 1024**2:
                raise ValueError("Excel 展开后过大，请减少空白格式或使用 DMS 原始 CSV")
        stream.seek(0)
        book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
        try:
            yield (xlsx_rows(sheet) for sheet in book.worksheets), xlsx_cell
        finally:
            book.close()
    else:
        book = xlrd.open_workbook(file_contents=stream.read(), on_demand=True, formatting_info=True,
                                  ragged_rows=True, logfile=StringIO())
        def sheets():
            for index in range(book.nsheets):
                sheet = book.sheet_by_index(index)
                yield ((i + 1, sheet.row(i)) for i in range(sheet.nrows))
                book.unload_sheet(index)
        try:
            yield sheets(), lambda cell, field, line: xls_cell(book, cell, field, line)
        finally:
            book.release_resources()


def workbook_rows(stream, suffix, required):
    """Discard cover sheets and title rows. Never silently choose between two exports."""
    try:
        with workbook(stream, suffix) as (sheets, convert):
            found = False
            for rows in sheets:
                for line, cells in rows:
                    if line > HEADER_ROWS:
                        break
                    header = [str(c.value or "").strip() for c in cells]
                    if not required.issubset(header):
                        continue
                    if found:
                        raise ValueError("Excel 中有多张 DMS 汇总表，请仅保留要导入的一张")
                    found = True
                    while header and not header[-1]:
                        header.pop()
                    if len(header) > MAX_COLUMNS:
                        raise ValueError("DMS 表头超过 150 列")
                    yield line, header
                    for index, values in rows:
                        if any(c.value not in (None, "") for c in values[len(header):]):
                            raise ValueError(f"第 {index} 行存在超出表头的内容，请核对列名")
                        yield index, [convert(values[i], key, index) if key and i < len(values) else ""
                                      for i, key in enumerate(header)]
                    break
            if not found:
                raise ValueError("未找到 DMS 工作表，请确认前 30 行包含「物料编码」和「DMS备件名称」")
    except (xlrd.XLRDError, CompDocError, InvalidFileException, BadZipFile, ParseError, StructError,
            IndexError, KeyError, OverflowError, TypeError, AssertionError) as exc:
        raise ValueError("无法读取 Excel，请确认文件未加密、内容完整且格式与扩展名一致") from exc
