"""Negotiated lossless transfer for the installed V4-1217 catalog only.

An ordinary GET always returns a complete workbook. A capable browser may keep
the three large, immutable DEFLATE streams in this tab. The authenticated request
still renders the current plan-specific workbook on each click.
"""
from binascii import crc32
from functools import lru_cache
import gzip
from hashlib import sha256
from io import BytesIO
import json
import struct
from threading import Lock
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from .reference_archive import NAMES, STRINGS
from .v4_sources import SOURCE_1217

MEDIA = "application/vnd.easphub.plan-template-v1"
PACK_LOCK = Lock()
# Only the original two reference worksheets use this row encoding.
SHEETS = (
    "e75fef0bb63c1a35637e8712fe79b9ba805660f0c0e11dec244e1232cacb0904",
    "8f713bab9dc5179fc729f9ca706972b3eecf28a6f4ae8c9e42b817f363fafe16",
)
TAIL = (STRINGS, "xl/worksheets/sheet7.xml", "xl/worksheets/sheet8.xml")


def _pack_rows(xml):
    # XML 1.0 cannot contain 0, 1 or 2. Store repeated row structures once;
    # every byte including empty cells, styles, formula caches and gaps survives.
    if any(c in xml for c in (b"\0", b"\1", b"\2")):
        raise ValueError("Unexpected XML control character")
    marker = b'<row r="'
    start = xml.index(marker)
    prefix = xml[:start]
    shapes, rows = {}, BytesIO()
    number = 0
    while start < len(xml):
        number += 1
        end = xml.find(marker, start + len(marker))
        if end == -1:
            end = len(xml)
        token = str(number).encode() + b'"'
        if not xml.startswith(token, start + len(marker)):
            raise ValueError("Non-contiguous catalog rows")
        fields = xml[start:end].replace(token, b"\1").split(b"<v>")
        values = [f.partition(b"</v>") for f in fields[1:]]
        if any(not separator or b"\1" in value for value, separator, _ in values):
            raise ValueError("Unexpected cell value")
        shape = fields[0] + b"".join(b"<v>\2</v>" + suffix for _, _, suffix in values)
        index = shapes.setdefault(shape, len(shapes))
        rows.write(str(index).encode() + b"\0")
        rows.write(b"".join(val + b"\0" for val, _, _ in values))
        start = end
    # All fields are NUL-delimited: prefix, shape count, dictionary, then rows.
    encoded = b"\0".join((prefix, str(len(shapes)).encode(), *shapes, rows.getvalue()))
    return gzip.compress(encoded, compresslevel=5, mtime=0)


@lru_cache(maxsize=1)
def _pack_catalog(archive):
    with ZipFile(BytesIO(archive)) as ref:
        result = []
        for name, digest in zip(NAMES, SHEETS):
            xml = ref.read(name + ".xml")
            if sha256(xml).hexdigest() != digest:
                return None
            result.append(_pack_rows(xml))
            del xml
        return tuple(result)


def _encode(content, archive, cached):
    with ZipFile(BytesIO(content)) as book:
        tail = book.infolist()[-3:]
        if tuple(e.filename for e in tail) != TAIL or book.comment:
            return None
        headers = []
        for entry in tail:
            if entry.extra or entry.comment or entry.compress_type != ZIP_DEFLATED or entry.flag_bits:
                return None
            head = entry.FileHeader()
            if not content.startswith(head, entry.header_offset):
                return None
            headers.append(head)
        directory = content[book.start_dir:]
    # The cache identifier includes every original byte, including shared strings.
    key = sha256(archive).hexdigest()
    bodies = ()
    if cached != key:
        with PACK_LOCK:
            packed = _pack_catalog(archive)
        if not packed:
            return None
        start = tail[0].header_offset + len(headers[0])
        bodies = (content[start:start + tail[0].compress_size], *packed)
    prefix = tail[0].header_offset
    dynamic = b"".join((content[:prefix], *headers, directory))
    manifest = json.dumps({
        "key": key, "prefix": prefix, "dynamic": len(dynamic),
        "headers": [len(h) for h in headers], "sizes": [len(b) for b in bodies],
        "hash": sha256(dynamic).hexdigest(), "sheets": SHEETS,
        "strings": sha256(bodies[0]).hexdigest() if bodies else None,
        "crc": crc32(dynamic), "stringsCrc": crc32(bodies[0]) if bodies else 0,
    }, separators=(",", ":")).encode()
    return b"".join((struct.pack("<I", len(manifest)), manifest, dynamic, *bodies))


def transfer(content, source, ref, cached):
    if (ref.get("standard") != SOURCE_1217 or ref.get("file_id") or
            not getattr(source, "archive", None) or source.overrides):
        return None
    try:
        return _encode(content, source.archive, cached)
    except (ValueError, KeyError, BadZipFile, NotImplementedError, struct.error):
        # A nonstandard workbook can always use the regular XLSX download.
        return None


def warm_catalog():
    """Prepare compact sheets once, outside transactions and off the web startup path."""
    import logging
    from .db import transaction
    from .models import V4Source
    from .reference_archive import archive_id
    try:
        with transaction() as db:
            record = db.get(V4Source, archive_id(SOURCE_1217))
            if record is None:
                return
            archive = record.payload
        with PACK_LOCK:
            _pack_catalog(archive)
    except Exception:
        logging.getLogger("uvicorn.error").warning("模板预加载失败，仍可使用普通下载", exc_info=True)
