"""Compact, immutable FOB USD / cm³ lookups for a published V4 standard."""

import json
import zlib
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from sqlalchemy.orm import object_session

from . import v4
from .numbers import serial

# Digest of the two effective lookup columns of the original 1211 workbook.
BASELINE_SOURCE = "2273b792792c23340211bb2756aa020d60c566644365930a36dc80b687f4365c"
PRICE_SHEET, VOLUME_SHEET = "价格", "体积"
LIMIT_BYTES = 32 * 1024 * 1024


def sku(value):
    return str(value or "").strip().casefold()


def read_columns(book, wanted=None, diagnostics=None):
    """Excel uses the last price match and the first volume match, up to row 80000."""
    lookup = {}
    for sheet, field, title, standard in ((PRICE_SHEET, 0, "价格", 13), (VOLUME_SHEET, 1, "体积", 39)):
        if sheet not in book.sheetnames:
            raise ValueError("V4 工作簿需要价格和体积两个工作表")
        ws = book[sheet]
        header = next(ws.values, ())
        # The official workbook and the system's compact two-column lookup tables.
        if len(header) >= standard and header[standard - 1] == title:
            col = standard
        elif len(header) >= 2 and header[1] in (title, "FOB USD", "Volume (cm³)"):
            col = 2
        else:
            raise ValueError(f"{sheet}表缺少{title}列")
        if not header or header[0] not in ("物料编码", "物料号", "Material number"):
            raise ValueError(f"{sheet}表缺少物料编码")
        seen = set()
        for row in ws.iter_rows(
            min_row=2, max_row=min(ws.max_row or 80000, 80000), max_col=col, values_only=True
        ):
            key = sku(row[0])
            if not key or (wanted is not None and key not in wanted):
                continue
            value = v4.amount(row[col - 1])
            normalized = serial(value) if value is not None else None
            pair = lookup.setdefault(key, [None, None])
            if diagnostics is not None:
                if row[col - 1] not in (None, "") and (value is None or value < 0):
                    diagnostics.setdefault(key, set()).add(("price_invalid", "volume_invalid")[field])
                if key in seen and normalized != pair[field]:
                    diagnostics.setdefault(key, set()).add(("price_conflict", "volume_conflict")[field])
            if field == 0 or key not in seen:
                pair[field] = normalized
            seen.add(key)
    return lookup


def pack(lookup):
    raw = json.dumps(lookup, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return sha256(raw).hexdigest(), zlib.compress(raw, 6)


def read_reference(blob, diagnostics=None):
    if len(blob) > LIMIT_BYTES:
        raise ValueError("V4 工作簿不能超过 32 MiB")
    try:
        with ZipFile(BytesIO(blob)) as archive:
            infos = archive.infolist()
            if len(infos) > 5000 or sum(i.file_size for i in infos) > 250 * 1024 * 1024:
                raise ValueError("工作簿解压后过大")
            if any(
                "vbaproject" in i.filename.lower() or "externallinks/" in i.filename.lower() for i in infos
            ):
                raise ValueError("不接受宏或外部链接工作簿")
        wb = load_workbook(BytesIO(blob), read_only=True, data_only=True)
        try:
            lookup = read_columns(wb, diagnostics=diagnostics)
        finally:
            wb.close()
    except (BadZipFile, KeyError, StopIteration) as exc:
        raise ValueError("无法读取 V4 数据源") from exc
    if not lookup:
        raise ValueError("价格和体积清单均为空")
    digest, compressed = pack(lookup)
    return digest, compressed, len(lookup)


@lru_cache(maxsize=3)
def unpack(blob):
    return json.loads(zlib.decompress(blob))


def reference(db, digest):
    from .models import V4Source

    if not digest or db is None:
        return {}
    sources = db.info.setdefault("v4_sources", {})
    if digest not in sources:
        record = db.get(V4Source, digest)
        sources[digest] = unpack(record.payload) if record else {}
    return sources[digest]


def basis(item, rule):
    lookup = reference(object_session(rule), rule.package.get("v4_source"))
    raw = (
        lookup.get(sku(item.get("material_code")), [None, None])
        if lookup
        else item.get("v4_lookup", [None, None])
    )
    return {"fob_usd": raw[0], "unit_cm3": raw[1]}


def source_checks(db, digest):
    from .models import Audit

    record = db.get(Audit, "v4-source-checks-" + digest) if digest else None
    return record.detail if record else None


def store(db, parsed, diagnostics=None):
    from .models import V4Source

    digest, payload, count = parsed
    if db.get(V4Source, digest) is None:
        from sqlalchemy.exc import IntegrityError

        try:
            with db.begin_nested():
                db.add(V4Source(id=digest, payload=payload, material_count=count))
                db.flush()
        except IntegrityError:
            # An identical source may have been installed by another administrator.
            from sqlalchemy import select

            if db.scalar(select(V4Source.id).where(V4Source.id == digest).with_for_update()) is None:
                raise
    if diagnostics is not None:
        from .models import Audit

        ident = "v4-source-checks-" + digest
        if not db.get(Audit, ident):
            db.add(
                Audit(
                    id=ident,
                    user_id="local-import",
                    action="核对 V4 源表",
                    detail={key: sorted(values) for key, values in diagnostics.items()},
                )
            )
    db.info.get("v4_sources", {}).pop(digest, None)
    return digest
