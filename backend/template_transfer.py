"""Negotiated lossless transfer for V4 templates and completed exports.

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
from . import catalog_transfer as catalog
from .v4_sources import SOURCE_1217

MEDIA = "application/vnd.easphub.plan-template-v1"
PACK_LOCK = Lock()
# Only the original two reference worksheets use this row encoding.
SHEETS = catalog.DIGESTS[:2]
TAIL = (STRINGS, "xl/worksheets/sheet7.xml", "xl/worksheets/sheet8.xml")
EXPORT_TAIL = (STRINGS, "xl/worksheets/sheet6.xml", "xl/worksheets/sheet7.xml")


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


def _encode(content, archive, cached, *, verify=False):
    with ZipFile(BytesIO(content)) as book:
        tail = book.infolist()[-3:]
        names = tuple(e.filename for e in tail)
        if (names != TAIL and not (verify and names == EXPORT_TAIL)) or book.comment:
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
        if verify:
            # Never infer a match from the version, file name, or browser's key.
            # All three digests come from the actual output, after any edits.
            order = (*names[1:], names[0])
            if len(set(book.namelist())) != len(book.infolist()):
                return None
            hashes = tuple(catalog.fingerprints(content, book, order, archive))
            key = "".join(hashes)
        else:
            key = sha256(archive).hexdigest()
    bodies = ()
    if cached != key:
        if verify and cached and cached[:128] == key[:128]:
            # Shared text may change independently, e.g. after Excel Save As.
            packed = ()
        else:
            if not archive or (verify and hashes[:2] != SHEETS):
                return None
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


def verified_transfer(db, content, cached):
    """V2 can also reuse matching bytes from an authorized uploaded workbook."""
    try:
        return _encode(content, catalog.installed(db), cached, verify=True)
    except (ValueError, KeyError, BadZipFile, NotImplementedError, struct.error):
        return None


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
        catalog.signatures(archive)
    except Exception:
        logging.getLogger("uvicorn.error").warning("模板预加载失败，仍可使用普通下载", exc_info=True)
