"""Fast reads for the large, regular reference sheets of an uploaded V4 plan.

The price, volume and air rules still run on every supplied row. An unfamiliar
sheet layout falls back to the ordinary openpyxl reader before yielding a row.
"""
from functools import lru_cache
from io import BytesIO
import re

from openpyxl.cell.text import Text
from openpyxl.reader.excel import ExcelReader, SHARED_STRINGS
from openpyxl.utils import get_column_letter
from openpyxl.worksheet._reader import _cast_number
from openpyxl.xml.functions import iterparse
from openpyxl.xml.constants import SHEET_MAIN_NS


class _Reader(ExcelReader):
    # Both the data and formula view have exactly the same string table.
    # Share it within this upload only. Keep the standard rich-text reader.
    def read_strings(self):
        if self.shared_strings:
            return
        part = self.package.find(SHARED_STRINGS)
        if part is None:
            return
        si, t = ("{%s}%s" % (SHEET_MAIN_NS, name) for name in ("si", "t"))
        with self.archive.open(part.PartName[1:]) as stream:
            for _, element in iterparse(stream):
                if element.tag != si:
                    continue
                if len(element) == 1 and element[0].tag == t:
                    text = element[0].text or ""
                else:
                    text = Text.from_tree(element).content
                self.shared_strings.append(text.replace("x005F_", ""))
                element.clear()


def plan_books(data):
    first = _Reader(BytesIO(data), read_only=True, data_only=True)
    second = _Reader(BytesIO(data), read_only=True, data_only=False)
    try:
        first.read()
        second.shared_strings = first.shared_strings
        second.read()
        return first.wb, second.wb
    except Exception:
        first.archive.close()
        second.archive.close()
        raise


@lru_cache(maxsize=8)
def _row_pattern(width, columns):
    # Match the entire row, including explicit coordinates and order. Only
    # retain selected values. Empty cells and missing coordinates are distinct.
    parts = [rb'<row r="(?P<r>[0-9]+)"[^<>]*>']
    for i in range(1, width + 1):
        col = get_column_letter(i).encode()
        cell = rb'<c r="' + col + rb'(?P=r)"'
        if i in columns:
            cell += rb'(?: s="([0-9]+)")?(?: t="(n|s|b|str|e)")?'
            cell += rb'(?:/>|>(?:<f(?: [^<>]*)?/>|<f(?: [^<>]*)?>[^<]*</f>)?(?:<v>([^<&]*)</v>)?</c>)'
        else:
            cell += rb'(?: s="[0-9]+")?(?: t="[a-z]+")?(?:/>|>(?:<v>[^<]*</v>)?</c>)'
        parts.append(b"(?:" + cell + b")?")
    return re.compile(b"".join(parts) + b"</row>")


def _values(ws, match, columns, width):
    values = [None] * width
    fields = match.groups()
    for pos, index in enumerate(columns):
        i = 1 + 3 * pos
        style, kind, value = fields[i:i + 3]
        if not value:
            continue
        if kind == b"s":
            value = ws._shared_strings[int(value)]
        elif kind == b"b":
            value = bool(int(value))
        elif kind in (b"str", b"e"):
            value = value.decode("utf8")
        else:
            if int(style or 0) in ws.parent._date_formats:
                raise ValueError("use Excel date conversion")
            value = _cast_number(value.decode("ascii"))
        values[index - 1] = value
    return values


def _project(ws, columns, limit):
    width = ws.max_column
    if width not in (14, 61) or max(columns) > width or not 1000 <= (ws.max_row or 0) <= limit:
        return None
    if not getattr(ws, "_get_source", None) or not ws.parent.data_only:
        return None
    pattern = _row_pattern(width, columns)
    rows = []
    # Read in blocks so the 120 MB worksheet is never materialized in memory.
    with ws._get_source() as stream:
        buf = stream.read(1024 * 1024)
        start = buf.find(b"<sheetData>")
        if start < 0 or b"<!" in buf[:start]:
            return None
        pos = start + len(b"<sheetData>")
        if not buf.startswith(b'<row r="1"', pos):
            return None
        pos = buf.index(b"</row>", pos) + 6
        expected = 2
        while True:
            if len(buf) - pos < 65536:
                buf = buf[pos:] + stream.read(1024 * 1024)
                pos = 0
            if buf.startswith(b"</sheetData>", pos):
                if expected != ws.max_row + 1:
                    return None
                while stream.read(1024 * 1024):
                    pass  # finish ZIP integrity validation
                return rows
            match = pattern.match(buf, pos)
            if not match or int(match[1]) != expected or expected > limit:
                return None
            rows.append(_values(ws, match, columns, max(columns)))
            expected += 1
            pos = match.end()


def catalog_rows(ws, *columns):
    selected = tuple(sorted({1, *columns} - {0}))
    limit = min(ws.max_row or 80000, 80000)
    try:
        projected = _project(ws, selected, limit)
    except (ValueError, KeyError, IndexError, AttributeError):
        projected = None
    if projected is not None:
        return projected
    return ws.iter_rows(min_row=2, max_row=limit, max_col=max(selected), values_only=True)
