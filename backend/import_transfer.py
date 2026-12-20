"""Lossless transport for large plan sheets.

The client transmits the original ZIP headers and all other entries unchanged.
PRU2 adds row dictionaries and digest references to identical installed XML.
Verify both the uncompressed digest and Excel ZIP CRC before queuing the job.
"""
from binascii import crc32
from hashlib import sha256
from io import BytesIO
from struct import Struct, error as StructError, unpack_from
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
import zlib

MEDIA = "application/vnd.easphub.plan-upload-v1"
REUSE_MEDIA = "application/vnd.easphub.plan-upload-v2"
LIMIT = 32 * 1024 * 1024
MEMBERS = {"xl/worksheets/sheet7.xml", "xl/worksheets/sheet8.xml"}
PART = Struct("<III32s")
MARKER = b'<row r="'


def _check(condition):
    if not condition:
        raise ValueError("Invalid compact workbook")


def needs_reference(data):
    """Avoid a large database read for Excel files that sent both tables."""
    if len(data) < 37 or data[36] not in (2, 3) or len(data) < 37 + data[36] * PART.size:
        return False
    return any(PART.unpack_from(data, 37 + i * PART.size)[2] == 0 for i in range(data[36]))


def _expand(line, shapes):
    fields = line.split(b"\3")
    token = fields[0]
    if token.startswith(b"+"):
        _check(token.startswith(b"+\1") and token.count(b"\2") < 1024)
        shapes.append(token[1:].split(b"\2"))
        shape = shapes[-1]
    else:
        _check(len(token) <= 5 and token.isdigit() and int(token) < len(shapes))
        shape = shapes[int(token)]
    _check(len(fields) == len(shape))
    parts = [None] * (2 * len(fields) - 1)
    parts[::2], parts[1::2] = shape, fields[1:]
    return b"".join(parts)


def _sheet(stream, entry, packed, digest, dictionary):
    _check(entry.file_size <= 140 * 1024 * 1024)
    decoder = zlib.decompressobj(31)
    raw = decoder.decompress(packed, entry.file_size + 1)
    _check(decoder.eof and not decoder.unused_data and len(raw) <= entry.file_size)
    _check(0 < raw.count(b"\0") <= 80000)
    checksum, size, pos = 0, 0, 0
    hasher = sha256()
    shapes = []
    row = 0
    while pos < len(raw):
        end = raw.find(b"\0", pos)
        if end == -1:
            end = len(raw)
        _check(end - pos <= 1024 * 1024)
        line = raw[pos:end]
        if row:
            if dictionary:
                _check(line.count(b"\3") < 1024)
                line = _expand(line, shapes)
            line = MARKER + line.replace(b"\1", str(row).encode() + b'"')
        size += len(line)
        _check(size <= entry.file_size)
        hasher.update(line)
        checksum = crc32(line, checksum)
        stream.write(line)
        row += 1
        pos = end + 1
    _check(size == entry.file_size and checksum == entry.CRC and hasher.digest() == digest)


def _restore(data, archive):
    from .catalog_transfer import copy_verified, UPLOAD
    _check(36 + 2 * PART.size < len(data) <= LIMIT and data[:4] in (b"PRU1", b"PRU2"))
    v2 = data[:4] == b"PRU2"
    offset, count = (37, data[36]) if v2 else (36, 2)
    _check(count in (2, 3))
    required = set(UPLOAD[:count])
    # Keep the original file offsets so the ZIP reader can validate the original
    # directory. Gaps are filled only after both ranges have passed size checks.
    cursor = offset + count * PART.size
    chunks = {}
    skeleton = BytesIO()
    for i in range(count):
        start, length, size, digest = PART.unpack_from(data, offset + i * PART.size)
        gap = start - skeleton.tell()
        _check(gap >= 30 and start + length <= LIMIT and size < length and (size or v2))
        _check(cursor + gap + size <= len(data))
        skeleton.write(data[cursor:cursor + gap])
        cursor += gap
        chunks[start] = (length, memoryview(data)[cursor:cursor + size], digest)
        cursor += size
        skeleton.seek(length, 1)
    _check(skeleton.tell() + len(data) - cursor <= LIMIT)
    skeleton.write(data[cursor:])
    output = BytesIO()
    with ZipFile(skeleton) as book, ZipFile(output, "w", ZIP_DEFLATED, compresslevel=3) as out:
        entries = book.infolist()
        _check(len(entries) <= 5000 and sum(i.file_size for i in entries) <= 250 * 1024 * 1024)
        names = {i.filename for i in entries}
        _check(len(names) == len(entries) and required <= names)
        _check(not any("vbaproject" in n.lower() or "externallinks/" in n.lower() for n in names))
        for entry in entries:
            _check(entry.compress_type in (0, ZIP_DEFLATED) and not entry.flag_bits & 1)
            if entry.filename in required:
                header = entry.header_offset
                skeleton.seek(header)
                local = skeleton.read(30)
                _check(local.startswith(b"PK\x03\x04") and entry.compress_type == ZIP_DEFLATED)
                name_len, extra_len = unpack_from("<HH", local, 26)
                _check(skeleton.read(name_len) == entry.filename.encode())
                length, packed, digest = chunks.pop(header + 30 + name_len + extra_len)
                _check(length == entry.compress_size)
                if not packed:
                    copy_verified(archive, out, entry, digest)
                else:
                    _check(entry.filename in MEMBERS)
                    with out.open(entry.filename, "w") as stream:
                        _sheet(stream, entry, packed, digest, v2)
            else:
                out.writestr(entry.filename, book.read(entry))
            _check(output.tell() <= LIMIT)
    _check(not chunks and output.tell() <= LIMIT)
    # file_hash continues to identify the actual .xlsx archived on the server.
    return output.getvalue(), data[4:36].hex()


def restore_upload(data, archive=None):
    try:
        return _restore(data, archive)
    except (ValueError, KeyError, BadZipFile, EOFError, OSError, RuntimeError, StructError, zlib.error) as error:
        raise ValueError("请使用普通方式重新上传") from error
