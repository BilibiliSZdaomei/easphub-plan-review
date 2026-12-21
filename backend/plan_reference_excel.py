"""Select the private master workbook for a single authorized plan version."""
from functools import lru_cache
from hashlib import sha256
import re
from types import SimpleNamespace

from sqlalchemy import select

from . import catalog_transfer, reference_archive, v4_sources as vs
from .plan_values import export_reference, template_source


def catalog_reference(db, rows, warehouse, package, *, batch_id=None):
    """Freeze a trusted file identity, never an upload path or a filtered item set."""
    from .models import Job
    digest = vs.resolved_digest(db, package.get("v4_source"))
    result = {"standard": digest}
    ref = next((r["input"]["reference_book"] for r in rows if r["input"].get("reference_book")), None)
    if ref:
        from .plan_sources import workbook_scope
        warehouse = workbook_scope(db, warehouse, batch_id, ref["job_id"])
        saved = db.execute(select(Job.payload, Job.result["file_hash"].as_string()).where(
            Job.id == ref["job_id"], Job.kind == "import", Job.warehouse == warehouse,
            Job.committed_id.is_not(None))).first()
        if not saved or ref["sha256"] != saved[1]:
            raise ValueError("无法核对原计划工作簿，请重新导入完整工作簿")
        result.update(file_id=saved[0]["file_id"], sha256=saved[1])
    # A two-column legacy file supplies values only. It must never shorten the
    # installed lists, including when a filter matches none of the changed items.
    defaults = vs.reference(db, digest)
    changes = {}
    for row in rows:
        item = row["input"]
        if ref and (item.get("source") or {}).get("job_id", ref["job_id"]) == ref["job_id"]:
            continue
        code = item["material_code"]
        before = defaults.get(vs.sku(code), [None, None])
        for i in vs.workbook_fields(item):
            value = item["v4_lookup"][i]
            if ref or value != before[i]:
                changes.setdefault(code, {})[("M", "AM")[i]] = value
    if changes:
        result["overrides"] = changes
    return result


def uploaded_book(ref, files):
    name = ref["file_id"]
    if re.fullmatch(r"[a-f0-9]{32}\.xlsx", name):
        path = files / name
        from . import file_store
        if file_store.regular(file_store.stored_path(path)):
            data = file_store.read(path, vs.LIMIT_BYTES)
            if sha256(data).hexdigest() == ref["sha256"]:
                return data
    raise ValueError("原计划的价格、体积工作表缺失或已变更，请重新导入完整工作簿")


# A second export often follows immediately after changing a filter. The
# authenticated file's exact bytes, not its name, are the cache key.
_uploaded_archive = lru_cache(maxsize=1)(catalog_transfer.extract)


def catalog_source(db, ref, files, rows):
    """Use the exact original sheets, not a reconstruction from the lookup index."""
    if ref.get("file_id"):
        data = uploaded_book(ref, files)
        archive = catalog_transfer.installed(db) if ref.get("standard") == vs.SOURCE_1217 else None
        return SimpleNamespace(archive=_uploaded_archive(data, archive), overrides=ref.get('overrides'))
    digest = ref.get("standard")
    source = vs.source_record(db, digest) if digest else None
    if source:
        full = vs.source_record(db, reference_archive.archive_id(source.id))
        if full:
            return SimpleNamespace(archive=full.payload, overrides=ref.get('overrides'))
    # Development instances and historical sites can have only the lookup index.
    return template_source(source, rows, ref.get('overrides'))


def add_reference_sheets(book, payload):
    """Names only. The original worksheet XML is streamed in after the plan is saved."""
    from openpyxl import load_workbook
    from .template_assets import V4_1217_ASSET

    template = load_workbook(V4_1217_ASSET, read_only=True)
    try:
        for name in reference_archive.NAMES:
            sheet = book.create_sheet(name)
            sheet.append(next(template[name].values))
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
    finally:
        template.close()
    values = payload.get("plan_reference")
    if values is None:
        values = export_reference(payload["items"], {})
    return {vs.sku(code): pair for code, pair in values.items()}


def finish_reference_sheets(content, payload, numbers):
    from .template_assets import populate_reference
    source = payload.get("_catalog") or template_source(None, payload["items"])
    if source and getattr(source, "archive", None):
        return reference_archive.embed(content, source.archive, source.overrides)
    return populate_reference(content, source.payload, numbers) if source else content
