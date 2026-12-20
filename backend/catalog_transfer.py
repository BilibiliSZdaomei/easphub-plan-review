"""Verify the precise workbook parts that can be shared across transfers."""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from . import reference_archive as ra, v4_sources as vs

NAMES = tuple(name + ".xml" for name in ra.NAMES) + (ra.STRINGS,)
UPLOAD = ("xl/worksheets/sheet7.xml", "xl/worksheets/sheet8.xml", ra.STRINGS)
DIGESTS = (
    "e75fef0bb63c1a35637e8712fe79b9ba805660f0c0e11dec244e1232cacb0904",
    "8f713bab9dc5179fc729f9ca706972b3eecf28a6f4ae8c9e42b817f363fafe16",
    "5cce1389327dbabb54829c9fd809c773ac3dc0468c4afd2ac8b435c2dcea5e24",
)


def installed(db):
    record = vs.source_record(db, ra.archive_id(vs.SOURCE_1217))
    return record.payload if record is not None else None


def for_upload(db, rule):
    from sqlalchemy import select
    from .models import V4Source
    from .template_1217 import LAYOUT_ID
    from .v4 import has_indicators
    package = rule.package if rule else {}
    if (package.get("v4_source") == vs.SOURCE_1217 and has_indicators(package)
            and len(db.scalars(select(V4Source.id).where(V4Source.id.in_((vs.SOURCE_1217, LAYOUT_ID)))).all()) == 2):
        return installed(db)


def _compressed(blob, entry):
    # Fast comparison only for our own unambiguous ZIP layout.
    head = entry.FileHeader()
    if (entry.compress_type != ZIP_DEFLATED or entry.extra or entry.flag_bits & ~0x800
            or not blob.startswith(head, entry.header_offset)):
        return None
    start = entry.header_offset + len(head)
    body = memoryview(blob)[start:start + entry.compress_size]
    return entry.file_size, entry.CRC, sha256(body).digest()


def _digest(book, entry):
    digest = sha256()
    if entry.file_size > 140 * 1024 * 1024:
        raise ValueError("Oversized reference")
    with book.open(entry) as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


@lru_cache(maxsize=1)
def signatures(archive):
    """Only trusted, fixed installation data is retained. Verify each member once."""
    try:
        with ZipFile(BytesIO(archive)) as ref:
            return tuple((_compressed(archive, ref.getinfo(name)), _digest(ref, ref.getinfo(name)))
                         for name in NAMES)
    except (ValueError, KeyError, BadZipFile, NotImplementedError):
        # A legacy catalog can use inline strings, or be absent during upgrade.
        return ((None, None),) * 3


def copy_verified(archive, target, entry, digest):
    index = UPLOAD.index(entry.filename)
    if not archive or digest.hex() != DIGESTS[index] or signatures(archive)[index][1] != digest.hex():
        raise ValueError("Unknown reference")
    with ZipFile(BytesIO(archive)) as ref:
        member = ref.getinfo(NAMES[index])
        if ((member.file_size, member.CRC) != (entry.file_size, entry.CRC)
                or not ra._copy_deflated(archive, member, target, entry.filename)):
            raise ValueError("Mismatched reference")


def fingerprints(blob, book, names, archive):
    known = signatures(archive) if archive else (None,) * 3
    for name, signature in zip(names, known):
        entry = book.getinfo(name)
        if signature and signature[0] and _compressed(blob, entry) == signature[0]:
            yield signature[1]
        else:
            yield _digest(book, entry)


def extract(blob, archive):
    """Copy the sanitized catalog only when all three XML streams match exactly.
    Keep the uploader's style table, including their changes to display formats.
    """
    if archive:
        with ZipFile(BytesIO(blob)) as book:
            paths = ra.sheet_paths(book)
            if len(paths) == 2 and ra.STRINGS in book.namelist():
                names = [paths[n] for n in ra.NAMES] + [ra.STRINGS]
                if (all(s[1] == d for s, d in zip(signatures(archive), DIGESTS))
                        and all(got == want for got, want in zip(fingerprints(blob, book, names, archive), DIGESTS))):
                    result = BytesIO()
                    with ZipFile(BytesIO(archive)) as ref, ZipFile(result, "w", ZIP_DEFLATED) as out:
                        out.writestr(ra.STYLES, book.read(ra.STYLES))
                        copied = all(ra._copy_deflated(archive, ref.getinfo(n), out, n) for n in NAMES)
                    if copied:
                        return result.getvalue()
    return ra.extract(blob)
