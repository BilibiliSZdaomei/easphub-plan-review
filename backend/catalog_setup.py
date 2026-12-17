"""Bind missing source sheets to current European V4 standards without recalculating plans."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from sqlalchemy import select

from . import template_1217, v4
from .catalog_data import is_reference_catalogs
from .catalog_store import CATALOG_NAMES, initialized_sheets, parse_sheet, replace_sheet, save_sheet
from .markets import EUROPE, MARKET_NAMES, market_key
from .models import Audit, Rule, RuleCatalog, V4Source, Warehouse
from .standard_1211 import MARKER as FIRST
from .standard_1212 import MARKER as ZERO
from .standard_1217 import MARKER as CURRENT

# Fingerprint uncompressed parts, independent of the ZIP timestamps and compression method.
LAYOUT_DIGEST = "54a37923635641b09525f386a59479c4338852ebb19bfed3e81ce7be80c6b232"
PARTS = sorted([template_1217.THEME, "xl/styles.xml"] +
               [template_1217.SHEET.format(i) for i in range(2, 7)])
LIMIT = 2 * 1024 * 1024


def verify_layout(blob):
    error = "V4-1217 补充资料校验未通过，请核对内部安装包。"
    if not blob or len(blob) > LIMIT:
        raise ValueError(error)
    try:
        with ZipFile(BytesIO(blob)) as ref:
            if sorted(ref.namelist()) != PARTS or sum(i.file_size for i in ref.infolist()) > 8 * LIMIT:
                raise ValueError(error)
            digest = sha256(b"".join(sha256(ref.read(name)).digest() for name in PARTS))
            if digest.hexdigest() != LAYOUT_DIGEST:
                raise ValueError(error)
    except (BadZipFile, RuntimeError) as exc:
        raise ValueError(error) from exc


def reference_sheets(layout):
    """Reuse the catalog importer without passing it a 24 MB workbook or raising its upload limit."""
    verify_layout(layout)
    book = Workbook()
    book.remove(book.active)
    for name in CATALOG_NAMES.values():
        book.create_sheet(name)
    frame, small = BytesIO(), BytesIO()
    book.save(frame)
    paths = {template_1217.SHEET.format(i): template_1217.SHEET.format(i + 3) for i in range(1, 4)}
    with ZipFile(frame) as grid, ZipFile(BytesIO(layout)) as ref, ZipFile(small, "w", ZIP_DEFLATED) as out:
        for name in grid.namelist():
            part = paths.get(name, name)
            out.writestr(name, ref.read(part) if part in PARTS else grid.read(name))
    parsed = {kind: parse_sheet(small.getvalue(), kind) for kind in CATALOG_NAMES}
    if not is_reference_catalogs({kind: rows for kind, (_, rows) in parsed.items()}):
        raise ValueError("V4-1217 分类清单与已核验的原始清单不一致。")
    return parsed


def _predecessors(db, rule):
    """Only follow recorded migration links. Never take a same-named warehouse's draft."""
    child = rule.id
    for marker in (CURRENT, ZERO, FIRST):
        audit = db.get(Audit, marker)
        if not audit or not audit.detail:
            continue
        links = audit.detail.get("rule_versions", {})
        parent = next((key for key, value in links.items() if value == child), None)
        if not parent:
            continue
        old = db.get(Rule, parent)
        if (not old or old.state not in ("PUBLISHED", "DISABLED") or
                (old.scope, old.scope_code) != (rule.scope, rule.scope_code)):
            break
        yield old.id
        child = old.id


def restore_catalogs(db):
    """Fill absent records only. A published empty sheet is a deliberate edit, as is a draft."""
    targets = db.scalars(select(Rule).where(Rule.state == "PUBLISHED", Rule.active.is_(True))
                         .order_by(Rule.id).with_for_update()).all()
    european = {w.code for w in db.scalars(select(Warehouse)) if market_key(w.market) in MARKET_NAMES}
    parsed = None
    changes = []
    for rule in targets:
        if not v4.is_v4(rule.package) or rule.package.get("v4_revision") != v4.REVISION:
            continue
        if not ((rule.scope == "DEFAULT" and rule.scope_code == EUROPE) or
                (rule.scope == "WAREHOUSE" and rule.scope_code in european) or
                (rule.scope == "MARKET" and market_key(rule.scope_code) in MARKET_NAMES)):
            continue
        missing = CATALOG_NAMES.keys() - initialized_sheets(db, rule.id)
        if not missing:
            continue
        parents = list(_predecessors(db, rule))
        filled = {}
        for kind in sorted(missing):
            prior = next((s for key in parents if (s := db.get(RuleCatalog, (key, kind))) is not None), None)
            if prior is not None:
                save_sheet(db, rule.id, kind, list(prior.columns), deepcopy(prior.rows))
                filled[kind] = {"source": prior.rule_id, "rows": len(prior.rows)}
            else:
                if parsed is None:
                    record = db.get(V4Source, template_1217.LAYOUT_ID)
                    parsed = reference_sheets(record.payload) if record else {}
                if kind in parsed:
                    columns, values = parsed[kind]
                    replace_sheet(db, rule.id, kind, columns, values)
                    filled[kind] = {"source": template_1217.LAYOUT_ID, "rows": len(values)}
        if filled:
            detail = {"rule_id": rule.id, "sheets": filled}
            db.add(Audit(user_id="local-setup", action="补齐 V4 分类清单", detail=detail))
            changes.append(detail)
            db.flush()
    return changes
