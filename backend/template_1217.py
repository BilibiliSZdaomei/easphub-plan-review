"""Assemble the eight-sheet 1217 template without distributing a populated plan.

Only the verified installation workbook supplies sheets 2–6. The current plan
can replace 价格 and 体积 but never the shared instructions or the three lists.
"""
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import re
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from .reference_archive import NS, REL, STYLES, STRINGS, merge_styles, remap_styles

ORIGINAL_SHA256 = "49a4c29b5eec172370860641e0011ed485090619f47798aa5dbcf3ff329d7c38"
LAYOUT_ID = sha256(("v4-template-sheets-v1:" + ORIGINAL_SHA256).encode()).hexdigest()
TABS = ("审核表", "说明", "Review Logic", "保养件清单", "油液清单", "用品精品清单", "价格", "体积")
THEME = "xl/theme/theme1.xml"
SHEET = "xl/worksheets/sheet{}.xml"
MISSING = "V4-1217 模板资料不完整，请管理员用原版《计划审核逻辑V4-1217.xlsx》重新初始化。"


def extract_layout(blob):
    """Select only trusted business sheets, without the user's plan, add-ins or linked images."""
    if sha256(blob).hexdigest() != ORIGINAL_SHA256:
        raise ValueError("请使用未经另存或修改的原版《计划审核逻辑V4-1217.xlsx》初始化模板。")
    result = BytesIO()
    with ZipFile(BytesIO(blob)) as book, ZipFile(result, "w", ZIP_DEFLATED) as out:
        sheets = ET.fromstring(book.read("xl/workbook.xml")).find(NS + "sheets")
        if tuple(s.get("name") for s in sheets) != TABS:
            raise ValueError(MISSING)
        parts = {SHEET.format(i): book.read(SHEET.format(i)) for i in range(2, 7)}
        # Inline just the strings used here. Price/volume sheets supplied by a
        # subsequent plan upload have an independent shared string dictionary.
        shared = re.compile(rb't="s"><v>(\d+)</v>')
        ids = {int(m[1]) for data in parts.values() for m in shared.finditer(data)}
        strings = {}
        if ids:
            for i, match in enumerate(re.finditer(rb"<si>(.*?)</si>", book.read(STRINGS), re.S)):
                if i in ids:
                    strings[i] = b't="inlineStr"><is>' + match[1] + b'</is>'
        for path, data in parts.items():
            data = shared.sub(lambda m: strings[int(m[1])], data)
            data = re.sub(rb'<drawing r:id="[^"]+"\s*/>', b'', data)
            if b'r:id=' in data or b' t="s"' in data:
                raise ValueError(MISSING)
            out.writestr(path, data)
        for path in (STYLES, THEME):
            out.writestr(path, book.read(path))
    return result.getvalue()


def _rule_columns(grid):
    columns = {key: {} for key in "DEFHIJ"}
    for row in grid:
        number = int(row.get("r"))
        if number < 3:
            continue
        for cell in row:
            key = cell.get("r").rstrip("0123456789")
            if key in columns and len(cell):
                text = "".join(cell.itertext())
                if text:
                    columns[key][number] = (Decimal(text) if key == "H" else text, cell)
    return columns


def _rules(original, configured):
    """Keep A:J intact, including text, formatting and gaps such as J37.
    Overlay only parameters and keyword lists changed in the bound standard.
    """
    grid = ET.fromstring(original).find(NS + "sheetData")
    rows = {int(row.get("r")): row for row in grid}
    current = _rule_columns(grid)
    desired = _rule_columns(ET.fromstring(configured).find(NS + "sheetData"))
    changed = False
    for key, cells in desired.items():
        old = current[key]
        if [v[0] for v in old.values()] == [v[0] for v in cells.values()]:
            continue
        for n in sorted(old.keys() | cells.keys()):
            if n not in rows:
                rows[n] = ET.SubElement(grid, NS + "row", r=str(n))
            row = rows[n]
            ref = key + str(n)
            dest = row.find(f"{NS}c[@r='{ref}']")
            if dest is None:
                dest = ET.SubElement(row, NS + "c", r=ref)
                sample = current[key].get(3)
                if sample and sample[1].get("s"):
                    dest.set("s", sample[1].get("s"))
                row[:] = sorted(row, key=lambda c: c.get("r").rstrip("0123456789"))
            dest[:] = []
            dest.attrib.pop("t", None)
            if n in cells:
                src = cells[n][1]
                dest.set("t", src.get("t", "n"))
                dest[:] = src[:]
        changed = True
    if not changed:
        return original
    grid[:] = [rows[n] for n in sorted(rows)]
    # Retain namespace declarations used by Excel's compatibility attributes.
    start = original.index(b"<sheetData>")
    end = original.index(b"</sheetData>") + len(b"</sheetData>")
    prefix = re.sub(rb'(<dimension ref="A1:J)\d+', lambda m: m[1]+str(max(rows)).encode(), original[:start])
    return prefix + ET.tostring(grid, encoding="utf-8") + original[end:]


def _override_names(overrides):
    """Store exact-match exceptions as named text arrays, without extra columns or tabs."""
    groups = {}
    for code, group in overrides.items():
        groups.setdefault(group, []).append('"' + code.replace('"', '""') + '"')
    names, checks = [], []
    for group, codes in groups.items():
        chunk, length = [], 0
        for code in [*codes, None]:
            if chunk and (code is None or length + len(code) > 7600):
                name = f"_PlanCodes{len(names)}"
                array = escape(";".join(chunk))
                names.append(f'<definedName name="{name}" hidden="1">{{{array}}}</definedName>')
                checks.append((name, group))
                chunk, length = [], 0
            if code is not None:
                chunk.append(code)
                length += len(code) + 1
    return "".join(names).encode(), checks


def _inline_calculations(review, companion, checks):
    """Move the private grid's five same-row expressions back into the review cells."""
    formulas = {}
    for match in re.finditer(rb'<c r="([B-E])(\d+)"><f>([^<]+)</f>', companion):
        formula = match[3].replace("'审核表'!".encode(), b'').replace("审核表!".encode(), b'')
        formulas[match[1], match[2]] = formula
    for number in {row for _, row in formulas}:
        value = '""'
        for name, group in checks:
            value = f'IF(SUMPRODUCT(--EXACT($A{number.decode()},{name}))>0,"{group}",{value})'
        formulas[b"A", number] = value.encode()
    # The source glossary has a blank J37. Include the last
    # original keyword even if the configured list was packed without gaps.
    review = re.sub(rb'\$J\$3:\$J\$(\d+)', lambda m: b'$J$3:$J$' + str(max(72, int(m[1]))).encode(), review)
    ref = re.compile(rb"'?" + "分类计算".encode() + rb"'?!([A-E])(\d+)")
    review = ref.sub(lambda m: formulas[m[1], m[2]], review)
    if not checks:
        # With no exceptions, use the keyword test directly.
        review = re.sub(rb'IF\(""="",(IFERROR\(SUMPRODUCT\([^<]*?,FALSE\)),""="[a-z_]+"\)', rb'\1', review)
    if "分类计算".encode() in review or b"#REF!" in review:
        raise ValueError("审核表公式引用不完整")
    return review


def _workbook(data, names):
    tabs = "".join(f'<sheet name="{name}" sheetId="{i}" state="visible" r:id="rId{i}"/>'
                   for i, name in enumerate(TABS, 1))
    data = re.sub(b"<sheets>.*?</sheets>", f"<sheets>{tabs}</sheets>".encode(), data, flags=re.S)
    # The platform's empty lookup sheets each had an A1-only filter. Those
    # names do not belong on the original catalogs or the restored lists.
    data = re.sub(rb'<definedName [^>]*localSheetId="[45]"[^>]*>[^<]*</definedName>', b'', data)
    return data.replace(b"</definedNames>", names + b"</definedNames>")


@lru_cache(maxsize=2)
def assemble(grid, layout, overrides):
    """Compose the template before streaming the two large, plan-specific tables."""
    output = BytesIO()
    names, checks = _override_names(dict(overrides))
    with ZipFile(BytesIO(grid)) as base, ZipFile(BytesIO(layout)) as ref, \
            ZipFile(output, "w", ZIP_DEFLATED) as out:
        styles, mapping = merge_styles(base.read(STYLES), ref.read(STYLES))
        for path in base.namelist():
            data = base.read(path)
            if path == "xl/workbook.xml":
                data = _workbook(data, names)
            elif path == "xl/_rels/workbook.xml.rels":
                data = data.replace(b'Id="rId7"', b'Id="rIdStyles"').replace(b'Id="rId8"', b'Id="rIdTheme"')
                extra = "".join(f'<Relationship Type="{REL}/worksheet" Target="/{SHEET.format(i)}" Id="rId{i}"/>'
                                for i in (7, 8))
                data = data.replace(b"</Relationships>", extra.encode() + b"</Relationships>")
            elif path == "[Content_Types].xml":
                extra = "".join(f'<Override PartName="/{SHEET.format(i)}" '
                                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                                for i in (7, 8))
                data = data.replace(b"</Types>", extra.encode() + b"</Types>")
            elif path == STYLES:
                data = styles
            elif path == THEME:
                data = ref.read(path)
            elif path == SHEET.format(1):
                data = _inline_calculations(data, base.read(SHEET.format(4)), checks)
                data = remap_styles(data, mapping)
            elif path == SHEET.format(3):
                data = _rules(ref.read(path), data)
            elif path in (SHEET.format(2), SHEET.format(4)):
                data = ref.read(path)
            elif path in (SHEET.format(5), SHEET.format(6)):
                index = 5 if path == SHEET.format(5) else 6
                out.writestr(SHEET.format(index + 2), remap_styles(data, mapping))
                data = ref.read(path)
            out.writestr(path, data)
    return output.getvalue()
