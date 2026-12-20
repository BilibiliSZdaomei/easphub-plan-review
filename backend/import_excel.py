"""Fast reads for the large, regular reference sheets of an uploaded V4 plan.

The price, volume and air rules still run on every supplied row. An unfamiliar
sheet layout falls back to the ordinary openpyxl reader before yielding a row.
"""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import re
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED

from openpyxl.cell.text import Text
from openpyxl.reader.excel import ExcelReader, SHARED_STRINGS
from openpyxl.utils import get_column_letter
from openpyxl.worksheet._reader import _cast_number
from openpyxl.xml.functions import iterparse
from openpyxl.xml.constants import SHEET_MAIN_NS


class _Strings:
    """Parse ordinary text without allocating two XML nodes for every SKU.
    Delegate rich text, phonetics and nonstandard elements to the usual reader.
    """
    si, t = ("{%s}%s" % (SHEET_MAIN_NS, name) for name in ("si", "t"))

    def __init__(self):
        self.rows = []
        self.buffer = None
        self.rich = None
        self.inside = False

    def start(self, tag, attrib):
        if self.buffer is None:
            if tag == self.si:
                self.buffer = []
        elif tag == self.si:
            raise ValueError("Nested shared text")
        elif tag == self.t and not self.buffer and self.rich is None and not self.inside:
            self.inside = True
        else:
            if self.rich is None:
                if self.inside or self.buffer:
                    raise ValueError("Mixed shared text")
                self.rich = ET.TreeBuilder()
                self.rich.start(self.si, {})
            self.rich.start(tag, attrib)

    def data(self, text):
        if self.inside:
            self.buffer.append(text)
        elif self.rich is not None:
            self.rich.data(text)

    def end(self, tag):
        if self.rich is not None:
            self.rich.end(tag)
        if tag == self.si:
            value = Text.from_tree(self.rich.close()).content if self.rich else "".join(self.buffer)
            self.rows.append(value.replace("x005F_", ""))
            self.buffer = self.rich = None
        elif tag == self.t:
            self.inside = False

    def close(self):
        return self.rows


def _strings(raw):
    if b"<!" in raw or b"\0" in raw:
        return None
    return ET.fromstring(raw, parser=ET.XMLParser(target=_Strings()))


class _Reader(ExcelReader):
    # Both the data and formula view have exactly the same string table.
    # Share it within this upload only. Keep the standard rich-text reader.
    def read_strings(self):
        if self.shared_strings:
            return
        part = self.package.find(SHARED_STRINGS)
        if part is None:
            return
        member = self.archive.getinfo(part.PartName[1:])
        if member.file_size <= 16 * 1024 * 1024:
            try:
                values = _strings(self.archive.read(member))
            except (ValueError, ET.ParseError, LookupError):
                values = None
            if values is not None:
                self.shared_strings = values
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


def layout_book(stream):
    reader = _Reader(stream, read_only=True, data_only=False, keep_links=False)
    try:
        reader.read()
        return reader.wb
    except Exception:
        reader.archive.close()
        raise


def plan_books(data):
    first = _Reader(BytesIO(data), read_only=True, data_only=True)
    second = _Reader(BytesIO(data), read_only=True, data_only=False)
    try:
        first.read()
        strings = first.package.find(SHARED_STRINGS)
        if strings is not None:
            first.wb._plan_strings = strings.PartName[1:]
        second.shared_strings = first.shared_strings
        second.read()
        return first.wb, second.wb
    except Exception:
        first.archive.close()
        second.archive.close()
        raise


def catalog_key(book, names):
    """Identity of exactly the input to read_columns, independent of plan rows.
    Only the data-only view created by plan_books is eligible for reuse.
    """
    strings = getattr(book, "_plan_strings", None)
    if not strings or not book.data_only:
        return None
    archive = book._archive
    if len(archive.NameToInfo) != len(archive.infolist()):
        return None
    paths = [book[name]._worksheet_path for name in names] + [strings, "xl/styles.xml"]
    key = [book.epoch]
    with archive.fp.getbuffer() as data:
        for path in paths:
            entry = archive.NameToInfo.get(path)
            if not entry or entry.compress_type != ZIP_DEFLATED or entry.flag_bits & 1:
                return None
            # Opening checks names and overlapping members. Hash actual compressed
            # data, never the client-supplied checksum or a saved upload id.
            with archive.open(entry):
                start = archive.fp.tell()
                body = data[start:start + entry.compress_size]
                key.append((path, entry.file_size, entry.CRC, sha256(body).digest()))
    return tuple(key)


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
