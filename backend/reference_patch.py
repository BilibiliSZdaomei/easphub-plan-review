"""Merge prices and volumes from older partial uploads into complete V4 sheets.

Only the matched M/AM cells are changed. All other original cells and formulas
survive. Current full workbooks bypass this compatibility path.
"""
from io import BytesIO
import re
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from .v4_sources import sku


def _rows(data):
    pos = 0
    while True:
        start = data.find(b"<row ", pos)
        if start < 0:
            return
        end = data.index(b">", start) + 1
        pos = end if data[end-2:end] == b"/>" else data.index(b"</row>", end) + 6
        yield start, pos, data[start:pos]


def _code(row, texts):
    cell = re.search(rb'<c [^>]*\br="A\d+"[^>]*>', row)
    if not cell or cell[0].endswith(b"/>"):
        return ""
    content = row[cell.end():row.index(b"</c>", cell.end())]
    value = re.search(rb"<v>(.*?)</v>", content)
    if value:
        return sku(texts[int(value[1])] if b't="s"' in cell[0] else value[1].decode())
    if b"<is>" in content:
        return sku("".join(ET.fromstring(content).itertext()))
    return ""


def _change(row, index, col, value):
    address = f"{col}{index}".encode()
    existing = re.search(rb'<c [^>]*\br="' + address + rb'"[^>]*>', row)
    cell = b'<c r="' + address + b'"'
    if existing:
        if style := re.search(rb' s="\d+"', existing[0]):
            cell += style[0]
        start, end = existing.span()
        if not existing[0].endswith(b"/>"):
            end = row.index(b"</c>", end) + 4
    else:
        start = end = row.index(b"</row>")
        for match in re.finditer(rb'<c [^>]*\br="([A-Z]+)\d+"', row):
            letter = match[1].decode()
            if (len(letter), letter) > (len(col), col):
                start = end = match.start()
                break
    cell += b"/>" if value is None else b'><v>' + value.encode() + b'</v></c>'
    if col == "M":
        # Discard the old currency conversion cache without changing the formula.
        row = re.sub(rb'(<c r="N\d+"[^>]*><f[^>]*(?:/>|>[^<]*</f>))<v>[^<]*</v>', rb"\1", row)
    return row[:start] + cell + row[end:]


def apply(data, texts, index, overrides):
    column, edge = (("M", "N"), ("AM", "BI"))[index]
    updates = {sku(code): (code, fields[column]) for code, fields in overrides.items() if column in fields}
    if not updates:
        return data
    found = {}
    last = 1
    for start, end, row in _rows(data):
        last = int(re.search(rb'\br="(\d+)"', row)[1])
        if not 2 <= last <= 80000:
            continue
        key = _code(row, texts)
        if key in updates and (index == 0 or key not in found):
            found[key] = (start, end, last)
    out = BytesIO()
    cursor = 0
    for key, (start, end, line) in sorted(found.items(), key=lambda entry: entry[1][0]):
        out.write(data[cursor:start])
        out.write(_change(data[start:end], line, column, updates[key][1]))
        cursor = end
    close = data.index(b"</sheetData>", cursor)
    out.write(data[cursor:close])
    for key in sorted(updates.keys() - found.keys()):
        code, amount = updates[key]
        if amount is not None:
            last += 1
            if last > 80000:
                raise ValueError("参考清单超过公式范围，请核对第 80000 行之后的物料")
            out.write((f'<row r="{last}"><c r="A{last}" t="inlineStr"><is><t>{escape(code)}</t></is></c>'
                       f'<c r="{column}{last}"><v>{amount}</v></c></row>').encode())
    out.write(data[close:])
    return re.sub(rb'<dimension ref="[^"]+"', f'<dimension ref="A1:{edge}{last}"'.encode(), out.getvalue(), count=1)
