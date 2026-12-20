"""Frozen V4 lookups. Old sources contain two fields, 1217 adds air eligibility."""

import json
import zlib
from decimal import Decimal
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
SOURCE_1217 = "15b0323f75f53c570922c4411ee51d4d432af833d67697a060f9c231921933b1"
RESTRICTIONS = "不可运输方式"
PRICE_SHEET, VOLUME_SHEET = "价格", "体积"
LIMIT_BYTES = 32 * 1024 * 1024
# Original V4 column N is =M[row]*0.894. This is a workbook factor, not a live quote.
EUR_PER_USD = Decimal("0.894")


def sku(value):
    return str(value or "").strip().casefold()


def read_columns(book, wanted=None, diagnostics=None, *, provided=None, euros=None):
    """Excel uses the last price match and the first volume match, up to row 80000."""
    lookup = {}
    air_col = 0
    for sheet, field, title, standard in ((PRICE_SHEET, 0, "价格", 13), (VOLUME_SHEET, 1, "体积", 39)):
        if sheet not in book.sheetnames:
            if provided is not None:
                continue
            raise ValueError("V4 工作簿需要价格和体积两个工作表")
        ws = book[sheet]
        header = next(ws.values, ())
        # The official workbook and the system's compact two-column lookup tables.
        if len(header) >= standard and header[standard - 1] == title:
            col = standard
        elif len(header) >= 2 and header[1] in (title, ("FOB USD", "Volume (cm³)")[field]):
            col = 2
        elif provided is not None and field == 1 and RESTRICTIONS in header:
            # Some 1217 workbooks carry only the air restrictions.
            for key, air in workbook_air(book, wanted).items():
                lookup.setdefault(key, [None, None]).append(air)
            continue
        else:
            raise ValueError(f"{sheet}表缺少{title}列")
        if not header or header[0] not in ("物料编码", "物料号", "Material number"):
            raise ValueError(f"{sheet}表缺少物料编码")
        air_col = header.index(RESTRICTIONS) + 1 if field == 1 and RESTRICTIONS in header else 0
        euro_col = (header.index("FOB欧元价格") + 1
                    if field == 0 and euros is not None and "FOB欧元价格" in header else 0)
        seen = set()
        if provided is not None:
            from .import_excel import catalog_rows
            rows = catalog_rows(ws, col, air_col, euro_col)
        else:
            rows = ws.iter_rows(min_row=2, max_row=min(ws.max_row or 80000, 80000),
                                max_col=max(col, air_col, euro_col), values_only=True)
        for row in rows:
            key = sku(row[0])
            if not key or (wanted is not None and key not in wanted):
                continue
            if provided is not None:
                provided.setdefault(key, set()).add(field)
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
                if euro_col:
                    eur = v4.amount(row[euro_col - 1])
                    euros.pop(key, None)
                    # Preserve a distinct N value, ignoring Excel's float noise.
                    if (value is not None and value >= 0 and eur is not None and eur >= 0
                            and abs(eur - value * EUR_PER_USD) > Decimal("0.000000001")):
                        euros[key] = serial(eur)
                if air_col:
                    raw = row[air_col - 1]
                    pair.append(None if raw == "#无" else v4.air_allowed(raw))
            seen.add(key)
    if air_col:
        for pair in lookup.values():
            if len(pair) == 2:
                pair.append(None)
    return lookup


def workbook_air(book, wanted):
    """Read only the first matching volume row, never trust the AD display cache."""
    if VOLUME_SHEET not in book.sheetnames or not wanted:
        return {}
    ws = book[VOLUME_SHEET]
    headers = next(ws.values, ())
    if RESTRICTIONS not in headers or headers[0] not in ("物料编码", "物料号", "Material number"):
        return {}
    limit = headers.index(RESTRICTIONS) + 1
    found = {}
    for row in ws.iter_rows(min_row=2, max_row=min(ws.max_row or 80000, 80000), max_col=limit, values_only=True):
        key = sku(row[0])
        if key in wanted and key not in found:
            found[key] = None if row[-1] == "#无" else v4.air_allowed(row[-1])
            if len(found) == len(wanted):
                break
    return found


def pack(lookup):
    raw = json.dumps(lookup, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return sha256(raw).hexdigest(), zlib.compress(raw, 6)


def is_full_book(book):
    for name, size, field in (("价格", 14, 13), ("体积", 61, 39)):
        if name not in book.sheetnames:
            return False
        ws = book[name]
        header = next(ws.values, ())
        if len(header) < size or header[field - 1] != name or ws.max_row == 1:
            return False
    return True


def read_reference(blob, diagnostics=None, *, require_full=False):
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
            if require_full:
                if not is_full_book(wb):
                    raise ValueError("初始化需要原始「价格」14 列、「体积」61 列的完整工作簿")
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
    if not digest or db is None:
        return {}
    sources = db.info.setdefault("v4_sources", {})
    if digest not in sources:
        record = source_record(db, digest)
        sources[digest] = unpack(record.payload) if record else {}
        db.info.setdefault("v4_source_ids", {})[digest] = record.id if record else None
    return sources[digest]


def resolved_digest(db, digest):
    """Report the actual source when a 1217 site still uses the old price table."""
    reference(db, digest)
    return db.info.get("v4_source_ids", {}).get(digest)


def source_record(db, digest):
    from .models import V4Source
    record = db.get(V4Source, digest)
    if record is None and digest == SOURCE_1217:
        # An existing installation can keep its 1211 prices and volumes.
        record = db.get(V4Source, BASELINE_SOURCE)
    return record


def workbook_fields(item):
    """Only explicit matches override the standard, including a deliberately cleared cell."""
    return item.get("lookup_fields", (0, 1) if item.get("lookup_state") == "workbook" else ())


# A worker keeps at most one checked reference index. Never retain a worksheet
# object, the plan's rows, its rule package, or the user's review results here.
_checked_catalog = None


def _plan_columns(book, wanted):
    global _checked_catalog
    from .import_excel import catalog_key
    key = catalog_key(book, (PRICE_SHEET, VOLUME_SHEET)) if wanted is None else None
    cached = _checked_catalog
    if key and cached and cached[0] == key:
        return cached[1]
    diagnostics, provided, euros = {}, {}, {}
    local = read_columns(book, wanted, diagnostics, provided=provided, euros=euros)
    if key and len(local) <= 80000:
        # Share the three possible field combinations across all materials.
        fields = ((0,), (1,), (0, 1))
        provided = {code: fields[2 if len(indices) == 2 else min(indices)]
                    for code, indices in provided.items()}
        _checked_catalog = key, (local, diagnostics, provided, euros)
    return local, diagnostics, provided, euros


def read_plan_references(book, items, standard=None, *, full_catalog=False):
    """Capture plan-level evidence without changing the shared V4 source."""
    wanted = {sku(item["material_code"]) for item in items}
    local, diagnostics, provided, euros = _plan_columns(book, None if full_catalog else wanted)
    for item in items:
        key = sku(item["material_code"])
        supplied = provided.get(key, set())
        raw = local.get(key, ())
        default = (standard or {}).get(key, ())
        if not raw and not default:
            continue
        pair = list(default[:2]) if default else [None, None]
        for field in supplied:
            pair[field] = raw[field]
        if len(default) > 2 and default[2]:
            pair.append(default[2])
        elif len(raw) > 2 and raw[2]:
            pair.append(raw[2])
        item["v4_lookup"] = pair
        if key in euros:
            item["lookup_eur"] = euros[key]
        if supplied:
            item["lookup_state"] = "workbook"
            item["lookup_fields"] = sorted(supplied)
            item["lookup_checks"] = sorted(diagnostics.get(key, ()))
    if not full_catalog or (standard and not standard.keys() <= local.keys()):
        return {}
    # Only a complete workbook may replace the source sheets. Save differences
    # for parts added by hand after upload without duplicating the full index.
    edits = {}
    for key, fields in provided.items():
        default = (standard or {}).get(key, [None, None])
        if key in euros or any(local[key][i] != default[i] for i in fields):
            edits[key] = [local[key][:2], sorted(fields), euros.get(key)]
    return {"full_catalog": True, "catalog_edits": edits}


def attach_catalog(db, rows, additions):
    """Apply the plan's offline changes to newly added materials as well."""
    from sqlalchemy import select
    from .models import Job
    ref = next((r["input"]["reference_book"] for r in rows if r["input"].get("reference_book")), None)
    if not ref:
        return
    edits = db.scalar(select(Job.result["catalog_edits"]).where(Job.id == ref["job_id"])) or {}
    for item in additions:
        item["reference_book"] = ref
        entry = edits.get(sku(item["material_code"]))
        if entry:
            pair, fields, euro = entry
            if euro is not None:
                item["lookup_eur"] = euro
            item.update(v4_lookup=list(pair), lookup_fields=fields, lookup_state="workbook")


def carry_plan_references(item, previous):
    """Quantity-only uploads and files with just one lookup sheet keep the other values."""
    prior = previous.get("v4_lookup")
    if not prior:
        return
    if "v4_lookup" not in item:
        for key in ("v4_lookup", "lookup_fields", "lookup_checks", "lookup_state", "lookup_eur"):
            if key in previous:
                item[key] = list(previous[key]) if isinstance(previous[key], list) else previous[key]
        return
    fields = set(workbook_fields(item))
    keep = set(workbook_fields(previous)) - fields
    pair = list(item["v4_lookup"])
    for index in keep:
        pair[index] = prior[index]
    if 0 in keep and "lookup_eur" in previous:
        item["lookup_eur"] = previous["lookup_eur"]
    if keep:
        item["lookup_fields"] = sorted(fields | keep)
        item["lookup_state"] = "workbook"
        prefixes = tuple(("price_", "volume_")[i] for i in keep)
        item["lookup_checks"] = sorted(set(item.get("lookup_checks", ())) |
                                       {c for c in previous.get("lookup_checks", ()) if c.startswith(prefixes)})
    if len(prior) > 2 and prior[2] and len(pair) == 2:
        pair.append(prior[2])
    item["v4_lookup"] = pair


def local_basis(item):
    raw = item.get("v4_lookup") or [None, None]
    result = {"fob_usd": raw[0], "unit_cm3": raw[1]}
    if len(raw) > 2 and raw[2] is not None:
        result.update(air_allowed=raw[2], air_source="workbook")
    return result


def prepare_air(rule, items):
    """Load DMS restrictions in batches. No lookups during review of a signed result."""
    if not rule or not v4.has_indicators(rule.package):
        return
    db = object_session(rule)
    if db is None:
        return
    from sqlalchemy import select
    from .dms_source import unpack as variants
    from .models import DmsItem

    table = reference(db, rule.package["v4_source"])
    cache = db.info.setdefault("dms_air", {})
    wanted = set()
    for item in items:
        key = sku(item.get("material_code"))
        known = table.get(key, ())
        local = item.get("v4_lookup") or ()
        if (key and key not in cache and not (len(known) > 2 and known[2])
                and not (len(local) > 2 and local[2])):
            wanted.add(key)
    keys = list(wanted)
    for pos in range(0, len(keys), 500):
        stmt = select(DmsItem.material_key, DmsItem.payload).where(
            DmsItem.material_key.in_(keys[pos:pos+500]), DmsItem.until.is_(None))
        for code, blob in db.execute(stmt):
            # One SKU can occur in multiple sales organisations.
            modes = [row[RESTRICTIONS] for row in variants(blob) if RESTRICTIONS in row]
            if modes:
                cache[code] = v4.air_allowed(",".join(modes))


def basis(item, rule):
    db = object_session(rule)
    lookup = reference(db, rule.package.get("v4_source"))
    key = sku(item.get("material_code"))
    result = local_basis(item)
    if lookup:
        raw = lookup.get(key, (None, None))
        supplied = workbook_fields(item)
        for index, field in enumerate(("fob_usd", "unit_cm3")):
            if index not in supplied:
                result[field] = raw[index]
        if len(raw) > 2 and raw[2]:
            result.update(air_allowed=raw[2], air_source="standard")
    if v4.has_indicators(rule.package):
        if not result.get("air_allowed") and db is not None:
            air = db.info.get("dms_air", {}).get(key)
            if air:
                result.update(air_allowed=air, air_source="dms")
    else:
        result.pop("air_allowed", None)
        result.pop("air_source", None)
    return result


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
    cache = db.info.get("v4_sources", {})
    cache.pop(digest, None)
    if digest == BASELINE_SOURCE:
        cache.pop(SOURCE_1217, None)
    return digest
