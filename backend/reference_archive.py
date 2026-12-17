"""Copy the two reference worksheets without rebuilding millions of cells.

The private source archive contains neither plan rows nor unrelated Excel parts.
Source cell style and shared string indices stay valid, including repeated rows,
blank cells, cached values and shared formulas. Platform-generated sheets use
inline strings and have their own styles.
"""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
import re
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED

from . import v4_sources as vs

NAMES = (vs.PRICE_SHEET, vs.VOLUME_SHEET)
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
STRINGS = "xl/sharedStrings.xml"
STYLES = "xl/styles.xml"


def sheet_paths(book):
    rels = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
    paths = {r.get("Id"): r.get("Target") for r in rels if r.get("Type", "").endswith("/worksheet")}
    sheets = ET.fromstring(book.read("xl/workbook.xml")).find(NS + "sheets")
    result = {}
    for sheet in sheets:
        if sheet.get("name") in NAMES:
            name = paths[sheet.get("{" + REL + "}id")]
            path = str(PurePosixPath("xl", name)).lstrip("/")
            if not path.startswith("xl/worksheets/") or ".." in path:
                raise ValueError("工作表路径异常")
            result[sheet.get("name")] = path
    return result


def archive_id(digest):
    # The checked lookup index retains its original identity on existing sites.
    return sha256(("v4-workbook:" + digest).encode()).hexdigest()


def _strings(raw, used):
    # Leave holes so the original cell indices still work. In particular do not
    # export strings from the uploaded review, other sheets or the uploader's notes.
    source = BytesIO(raw)
    output = BytesIO()
    index = 0
    for event, elem in ET.iterparse(source, events=("start", "end")):
        if event == "start" and elem.tag == NS + "sst":
            output.write(f'<sst xmlns="{NS[1:-1]}">'.encode())
        if event == "end" and elem.tag == NS + "si":
            if index not in used:
                output.write(b"<si><t/></si>")
            elif len(elem) == 1 and elem[0].tag == NS + "t" and not elem[0].attrib:
                # The common case is a plain name or material code. Keep one
                # namespace declaration for the table, not one for every code.
                text = escape(elem[0].text or "").replace("\r", "&#13;")
                output.write(b"<si><t>" + text.encode() + b"</t></si>")
            else:
                output.write(ET.tostring(elem, encoding="utf-8"))
            index += 1
            elem.clear()
    if used and max(used) >= index:
        raise ValueError("价格或体积表的文本索引超出范围")
    output.write(b"</sst>")
    return output.getvalue()


def extract(blob):
    """Keep only the two worksheets, their display styles and referenced text."""
    result = BytesIO()
    used = set()
    with ZipFile(BytesIO(blob)) as book, ZipFile(result, "w", ZIP_DEFLATED) as out:
        paths = sheet_paths(book)
        if len(paths) != 2:
            raise ValueError("请使用包含「价格」「体积」的完整 V4 工作簿")
        for name in NAMES:
            data = book.read(paths[name])
            if b"<!DOCTYPE" in data or b"<!ENTITY" in data or b"r:id=" in data:
                raise ValueError(f"{name}表包含独立附件，请使用原版工作表")
            if STRINGS in book.namelist():
                used.update(int(m[1]) for m in re.finditer(rb' t="s"[^>]*>\s*<v>([0-9]+)</v>', data))
            out.writestr(name + ".xml", data)
            del data
        out.writestr(STYLES, book.read(STYLES))
        if used:
            out.writestr(STRINGS, _strings(book.read(STRINGS), used))
    return result.getvalue()


def install(db, parsed, workbook):
    from .models import V4Source
    key = archive_id(parsed[0])
    if db.get(V4Source, key) is None:
        vs.store(db, (key, extract(workbook), parsed[2]))


def _append(target, node):
    target.append(node)
    target.set("count", str(len(target)))
    return len(target) - 1


def merge_styles(platform, reference):
    """Keep the original worksheet style ids. Shift only the smaller generated sheets."""
    dest = ET.fromstring(platform)
    source = ET.fromstring(reference)
    tables = {}
    for group, key in (("fonts", "fontId"), ("fills", "fillId"), ("borders", "borderId"), ("numFmts", "numFmtId")):
        target = dest.find(NS + group)
        rows = source.find(NS + group)
        if rows is None or not len(rows):
            continue
        if target is None:
            target = ET.Element(NS + group)
            dest.insert(0, target)
        mapping = {}
        if group == "numFmts":
            codes = {fmt.get("formatCode"): int(fmt.get(key)) for fmt in target}
            for fmt in rows:
                code, old = fmt.get("formatCode"), fmt.get(key)
                if code not in codes:
                    codes[code] = max([163, *codes.values()]) + 1
                    fmt.set(key, str(codes[code]))
                    _append(target, fmt)
                mapping[old] = str(codes[code])
        else:
            known = {ET.tostring(row): i for i, row in enumerate(target)}
            for index, row in enumerate(rows):
                signature = ET.tostring(row)
                if signature not in known:
                    known[signature] = _append(target, row)
                mapping[str(index)] = str(known[signature])
        tables[key] = mapping
    original = source.find(NS + "cellXfs")
    generated = dest.find(NS + "cellXfs")
    for style in original:
        for key, mapping in tables.items():
            value = style.get(key, "0")
            if value in mapping:
                style.set(key, mapping[value])
        style.set("xfId", "0")
    # Avoid accumulating styles when reimporting a previous platform export.
    known = {ET.tostring(row): i for i, row in enumerate(original)}
    mapping = {}
    for i, style in enumerate(generated):
        signature = ET.tostring(style)
        if signature not in known:
            known[signature] = _append(original, style)
        # Preserve the source index when equivalent formats occur more than
        # once, e.g. rows in 保养件清单 use styles 29/30, identical to 84/85.
        index = i if i < len(original) and ET.tostring(original[i]) == signature else known[signature]
        mapping[str(i).encode()] = str(index).encode()
    generated[:] = original[:]
    generated.set("count", str(len(generated)))
    return ET.tostring(dest, encoding="utf-8"), mapping


def remap_styles(data, mapping):
    return re.sub(rb'(<(?:[\w.-]+:)?(?:c|row|col) [^<>]*?\b(?:s|style)=")([0-9]+)"',
                  lambda m: m[1] + mapping[m[2]] + b'"', data)


def _string_link(name, data):
    if name == "xl/_rels/workbook.xml.rels":
        return data.replace(b"</Relationships>", (
            f'<Relationship Type="{REL}/sharedStrings" Target="sharedStrings.xml" Id="rIdCatalogStrings"/>'
            '</Relationships>').encode())
    if name == "[Content_Types].xml":
        return data.replace(b"</Types>", b'<Override PartName="/xl/sharedStrings.xml" '
                            b'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>')
    return data


def _copy_deflated(archive, member, target, name):
    """Reuse the compressed bytes produced by extract(). No XML expansion or second deflate.

    Only archives built with our fixed, non-ZIP64 layout take this path. Build a
    fresh local header for the new sheet name and let ZipFile emit the directory.
    """
    import struct
    from zipfile import ZipInfo

    if member.compress_type != ZIP_DEFLATED or member.flag_bits & ~0x800 or member.extra:
        return False
    offset = member.header_offset
    if archive[offset:offset+4] != b"PK\x03\x04":
        return False
    namesize, extrasize = struct.unpack_from("<HH", archive, offset + 26)
    start = offset + 30 + namesize + extrasize
    end = start + member.compress_size
    if end > len(archive) or archive[offset+30:offset+30+namesize] != member.filename.encode("utf-8"):
        return False
    info = ZipInfo(name, member.date_time)
    info.compress_type = member.compress_type
    info.file_size, info.compress_size, info.CRC = member.file_size, member.compress_size, member.CRC
    info.external_attr = member.external_attr
    # The target already has ordinary entries. It is always a seekable BytesIO.
    info.header_offset = target.start_dir
    target.fp.seek(info.header_offset)
    target.fp.write(info.FileHeader())
    target.fp.write(memoryview(archive)[start:end])
    target.start_dir = target.fp.tell()
    target.filelist.append(info)
    target.NameToInfo[name] = info
    return True


def embed(content, archive, overrides=None):
    output = BytesIO()
    with ZipFile(BytesIO(archive)) as ref, ZipFile(BytesIO(content)) as book, ZipFile(output, "w", ZIP_DEFLATED) as target:
        paths = sheet_paths(book)
        if len(paths) != 2 or STRINGS in book.namelist():
            raise ValueError("请检查平台模板中的价格、体积工作表")
        styles, mapping = merge_styles(book.read(STYLES), ref.read(STYLES))
        shared = STRINGS in ref.namelist()
        for entry in book.infolist():
            name = entry.filename
            if name in paths.values():
                continue
            data = book.read(entry)
            if name == STYLES:
                data = styles
            elif name.startswith("xl/worksheets/") and name.endswith(".xml"):
                data = remap_styles(data, mapping)
            elif shared:
                data = _string_link(name, data)
            target.writestr(entry, data)

        # The physical ZIP order does not affect the visible workbook tab order.
        # Keep the three reusable entries contiguous at the end for template downloads.
        texts = []
        if shared:
            if not _copy_deflated(archive, ref.getinfo(STRINGS), target, STRINGS):
                target.writestr(STRINGS, ref.read(STRINGS))
            if overrides:
                from openpyxl.reader.strings import read_string_table
                texts = read_string_table(BytesIO(ref.read(STRINGS)))
        for index, title in enumerate(NAMES):
            source, name = title + ".xml", paths[title]
            if overrides and any(("M", "AM")[index] in fields for fields in overrides.values()):
                from .reference_patch import apply
                target.writestr(name, apply(ref.read(source), texts, index, overrides))
            elif not _copy_deflated(archive, ref.getinfo(source), target, name):
                from shutil import copyfileobj
                with ref.open(source) as src, target.open(name, "w") as dst:
                    copyfileobj(src, dst, 1024 * 1024)
    return output.getvalue()


# Only cache the reusable empty template. Never cache plan-specific exports here.
template_with_sheets = lru_cache(maxsize=1)(embed)
