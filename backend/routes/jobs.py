"""Import jobs, error reports, templates, exports and file downloads."""

import csv
import json
from copy import deepcopy
from datetime import date
from io import StringIO
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from sqlalchemy import select

from .. import releases, snapshot_scope
from ..adapters import ENGLISH_FIELDS, FIELDS
from ..api_common import context, file_request_slot, once
from ..db import (
    Audit,
    Batch,
    Job,
    Rule,
    Snapshot,
    Version,
    Warehouse,
    audit,
    begin_report_snapshot,
    now,
    uid,
)
from ..exceptions import demand
from ..import_adjustments import available_adjustments
from ..job_access import checked_import_result, job_access, poll_job
from ..jobs import FILES
from ..markets import MARKET_NAMES, market_key
from ..periods import period_info
from ..plans import access as plan_access
from ..plans import calculation as plan_calculation
from ..roles import has_role
from ..rules import default_package, upgrade_to_v3_1130
from ..template_assets import TEMPLATE_ROWS, WORKBOOK_TEMPLATES, dated_v3_template, sized_template
from ..workbook_language import english_workbook

router = APIRouter()


@router.get("/versions/{version_id}/file-jobs")
def file_jobs(version_id: str, ctx=Depends(context, scope="function")):
    db, user = ctx
    batch, version = plan_access.read_projection(db, user, version_id, rows=False)
    return _file_headers(db, user, version.id)


@router.get("/file-jobs")
def my_plan_jobs(ctx=Depends(context, scope="function")):
    db, user = ctx
    return _file_headers(db, user)


def _file_headers(db, user, version_id=None):
    from ..plan_visibility import visible_batch_filter
    # Return headers only. Recheck current access, including recently handed-over plans.
    query = select(Job.id, Job.kind, Job.state, Job.created_at, Job.finished_at,
                             Job.attempts, Job.error, Job.committed_id, Job.payload["filename"].as_string(),
                             Job.payload["metadata"]["来源修订号"].as_integer(),
                             Batch.id, Batch.number, Batch.title, Version.id, Version.seq,
                             Job.result["issues_total"].as_integer(), Job.result["validation_total"].as_integer())
    query = (query.select_from(Job)
             .join(Version, Job.payload["version_id"].as_string() == Version.id)
             .join(Batch, Batch.id == Version.batch_id)
             .where(Job.user_id == user.id, Job.warehouse == Batch.warehouse,
                    Job.payload["storage_expired"].as_string().is_(None), visible_batch_filter(db, user)))
    if version_id:
        query = query.where(Version.id == version_id)
    jobs = db.execute(query.order_by(Job.created_at.desc(), Job.id.desc()).limit(30))
    return [dict(id=jid, kind=kind, state=state, created=created, finished=finished, attempts=attempts,
                 error=error, committed=bool(committed), filename=filename, revision=revision,
                 batch_id=bid, number=number, title=title, version_id=vid, seq=seq,
                 issues=issues, warnings=warnings)
            for jid,kind,state,created,finished,attempts,error,committed,filename,revision,
                bid,number,title,vid,seq,issues,warnings in jobs]


@router.get("/jobs/{job_id}")
def get_job(job_id: str, ctx=Depends(context, scope="function")):
    db, user = ctx
    j = poll_job(db, user, job_id)
    r = j.result or {}
    result = {
        "id": j.id,
        "kind": j.kind,
        "state": j.state,
        "error": j.error,
        "attempts": j.attempts,
        "committed_id": j.committed_id,
    }
    if j.kind == "import" and j.state == "DONE":
        r = checked_import_result(db, j)
        result.update(
            {
                "rows": len(r["items"]),
                "plan_format": r.get("plan_format"),
                "headers": r["headers"],
                "issues": r["issues"][:100],
                "issues_total": len(r["issues"]),
                "validation": r.get("validation", [])[:100],
                "preview": r["items"][:8],
                "net_mode": r["net_mode"],
                "filename": j.payload["filename"],
                "sheet": r["items"][0]["source"]["sheet"],
                "validation_total": len(r.get("validation", [])),
            }
        )
        if r.get("adjusted_quantities") and not j.committed_id:
            released = set()
            if j.payload.get("version_id"):
                batch_id = db.scalar(select(Version.batch_id).where(Version.id == j.payload["version_id"]))
                batch = db.get(Batch, batch_id)
                released = {
                    row["input"]["material_code"].casefold() for _, row in releases.release_rows(db, batch)
                }
            result["adjusted_quantities"] = available_adjustments(r, released)
            result["adjustments_released"] = len(r["adjusted_quantities"]) - len(
                result["adjusted_quantities"]
            )
    if j.kind == "export" and j.state == "DONE":
        from ..settings import API_PREFIX

        result.update(
            {
                "filename": r["filename"],
                "rows": r["rows"],
                "download_url": f"{API_PREFIX}/jobs/{j.id}/download",
            }
        )
    return result


@router.get("/jobs/{job_id}/download")
def download(job_id: str, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    j = job_access(db, user, job_id, lock=True)
    demand(j.state == "DONE", "文件尚未准备好", 409)
    if j.kind == "export":
        from ..exporting import EXECUTION_FORMAT, old_export_requires_refresh

        old_approved = (
            j.result.get("execution_format") != EXECUTION_FORMAT
            and (j.payload.get("metadata") or {}).get("版本状态") == "APPROVED"
        )
        version = (
            db.get(Version, j.payload["version_id"]) if old_approved and j.payload.get("version_id") else None
        )
        demand(
            not old_export_requires_refresh(j.payload, j.result, version),
            "此文件按旧规则生成，请在计划页重新导出。",
            409,
        )
        file_id = j.result["file_id"]
        filename = j.result["filename"]
    else:
        file_id = j.payload["file_id"]
        filename = j.payload["filename"]
    from .. import file_store
    demand(file_store.FILE.fullmatch(file_id), "文件编号无效", 404)
    file = FILES / file_id
    demand(file_store.regular(file_store.stored_path(file)), "文件缺失，请联系管理员", 404)
    if j.kind == "export" and j.payload.get("version_id"):
        audit(
            db,
            user,
            "下载文件",
            j.warehouse,
            j.payload["batch_id"],
            j.payload["version_id"],
            job_id=j.id,
            rows=j.result["rows"],
            filtered=j.payload.get("filtered", False),
            material_rows=j.payload.get("items"),
        )
    else:
        audit(db, user, "下载文件", j.warehouse, job_id=j.id)
    response = FileResponse(file, filename=filename)
    try:
        handles, streams, length = file_store.open_download(file)
    except (OSError, ValueError):
        raise HTTPException(409, "文件完整性校验未通过，请联系管理员。")

    def content():
        with handles:
            for stream in streams:
                yield from iter(lambda: stream.read(512 * 1024), b'')

    if (j.kind == "export" and request.headers.get("X-Plan-Template") == "2"
            and 8 * 1024 * 1024 <= length <= 32 * 1024 * 1024):
        from ..template_transfer import MEDIA, verified_transfer
        workbook = b"".join(content())
        packed = verified_transfer(db, workbook, request.headers.get("X-Plan-Catalog"))
        return Response(workbook if packed is None else packed,
                        media_type=response.media_type if packed is None else MEDIA,
                        headers={"Content-Disposition": response.headers["Content-Disposition"],
                                 "Cache-Control": "private, no-store",
                                 "Vary": "X-Plan-Template, X-Plan-Catalog"})
    return StreamingResponse(content(), media_type=response.media_type, background=BackgroundTask(handles.close),
                             headers={"Content-Disposition": response.headers["Content-Disposition"],
                                      "Content-Length": str(length)})


@router.get("/imports/{job_id}/errors")
def import_errors(job_id: str, ctx=Depends(context, scope="function")):
    db, user = ctx
    j = job_access(db, user, job_id)
    demand(j.kind == "import", "请选择导入文件")
    demand(j.state == "DONE", "请等待文件检查完成")
    buf = StringIO()
    w = csv.writer(buf)
    w.writerow(["文件", "工作表", "行号", "物料号", "字段", "原因", "修复提示", "单元格", "原值", "处理"])
    result = checked_import_result(db, j)
    for e in result.get("issues", []) + result.get("validation", []):
        values = [
            str(e[k]) if e.get(k) is not None else ""
            for k in ("file", "sheet", "row", "material_code", "field", "message", "repair_hint")
        ]
        values.extend(
            [
                e.get("cell", ""),
                e.get("raw_value", ""),
                "修复后导入" if e.get("severity") == "block" else "核对后提交",
            ]
        )
        w.writerow(["'" + v if v.lstrip().startswith(("=", "+", "-", "@")) else v for v in values])
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="import-errors.csv"'},
    )


@router.get("/template")
def template(
    request: Request,
    kind: str = "plan",
    version_id: str = "",
    period: str = "",
    ctx=Depends(context, scope="function"),
    lang: str = "zh",
    warehouse: str = "",
    rows: int | None = None,
):
    from time import perf_counter
    started = perf_counter()
    if rows is not None:
        demand(kind in ("v3", "v4", "plan") and rows in TEMPLATE_ROWS, "模板行数仅支持 100、500、1000 或 2000")
    if kind in ("v3", "v4"):
        db, user = ctx
        package = None
        if version_id:
            version = db.get(Version, version_id)
            demand(version is not None, "计划版本不存在", 404)
            batch = plan_access.batch_access(db, user, version.batch_id)
            package = db.get(Rule, version.rule_id).package
            if period_info(batch.period, strict=False)["start"]:
                demand(not period or period == batch.period, "模板月份与所选计划周期不一致")
                period = batch.period
            else:
                demand(period, "旧计划缺少标准周期，请选择模板月份")
        else:
            if warehouse:
                snapshot_scope.authorize(db, user, warehouse)
            code = warehouse or next(iter(user.warehouses), "")
            rule = plan_calculation.active_rule(db, code, required=False) if code else None
            package = rule.package if rule else upgrade_to_v3_1130(default_package("V3"))
        period = period or date.today().isoformat()[:7]
        current = package.get("model") == "V4"
        if kind == "v4" and not current:
            if version_id:
                raise HTTPException(422, "该计划未绑定 V4 标准，请按计划版本下载")
            package = default_package("V4")
            current = True
        source = layout = None
        if current:
            from ..plan_reference_excel import catalog_reference, catalog_source
            from ..v4 import has_indicators
            if has_indicators(package):
                from ..template_1217 import LAYOUT_ID, MISSING
                from ..models import V4Source
                companion = db.get(V4Source, LAYOUT_ID)
                demand(companion is not None, MISSING, 409)
                layout = companion.payload
            plan_items = version.items if version_id else []
            try:
                ref = catalog_reference(db, plan_items, batch.warehouse if version_id else warehouse, package,
                                        batch_id=batch.id if version_id else None)
                source = catalog_source(db, ref, FILES, plan_items)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
        # Existing direct download links keep their original workbook size and name.
        try:
            content = dated_v3_template(period, lang, package, source, rows=rows or 2000, layout=layout)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        label = "V4-" + package["v4_revision"][5:].replace("-", "") if current else "V3"
        size = (f"-{rows}rows" if lang == "en" else f"_{rows}行") if rows else ""
        filename = quote(
            f"Plan-review-{label}{size}-{period}.xlsx" if lang == "en" else f"计划审核{label}模板{size}_{period}.xlsx"
        )
        rendered = perf_counter()
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        protocol = request.headers.get("X-Plan-Template")
        if current and layout and protocol in ("1", "2"):
            from ..template_transfer import MEDIA, transfer, verified_transfer
            cached = request.headers.get("X-Plan-Catalog")
            packed = verified_transfer(db, content, cached) if protocol == "2" else transfer(content, source, ref, cached)
            if packed is not None:
                content, media = packed, MEDIA
        elapsed = (rendered - started) * 1000
        encoding = (perf_counter() - rendered) * 1000
        return Response(
            content,
            media_type=media,
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
                "Cache-Control": "private, no-store",
                "Vary": "X-Plan-Template, X-Plan-Catalog",
                "Server-Timing": f"render;dur={elapsed:.1f}, pack;dur={encoding:.1f}",
            },
        )
    if kind in WORKBOOK_TEMPLATES:
        asset, filename = WORKBOOK_TEMPLATES[kind]
        if kind == "plan" and (rows is not None or lang == "en"):
            content = english_workbook(asset, asset.stat().st_mtime_ns) if lang == "en" else asset.read_bytes()
            if rows is None:
                disposition = 'attachment; filename="Plan-quantity-update.xlsx"'
            else:
                content = sized_template(content, rows, quantity_only=True)
                name = f"Plan-quantity-update-{rows}rows.xlsx" if lang == "en" else f"补货计划模板_{rows}行.xlsx"
                disposition = f"attachment; filename*=UTF-8''{quote(name)}"
            return Response(
                content,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": disposition},
            )
        return FileResponse(
            asset,
            filename=filename,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    buf = StringIO()
    w = csv.writer(buf)
    w.writerow([ENGLISH_FIELDS[key] if lang == "en" else label for key, label in FIELDS.items()])
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="standard-data-template.csv"'},
    )


@router.post("/exports", dependencies=[Depends(file_request_slot, scope="function")])
def export(data: dict, request: Request, ctx=Depends(context, scope="function")):
    db, user = ctx
    begin_report_snapshot(db, will_write=True)
    batch, ver = plan_access.version_access(db, user, data.get("version_id"))
    from ..table_query import COLUMNS, query_items
    from ..return_feedback import project_rows

    def do():
        filtered = data.get("scope") == "filtered"
        reviewing = has_role(user, "REVIEWER") and ver.state in ("SUBMITTED", "IN_REVIEW")
        field = data.get("sort_key", "")
        direction = data.get("sort_direction", "asc")
        rule = db.get(Rule, ver.rule_id)
        rows = query_items(
            project_rows(db, ver, ver.items),
            data.get("q", "") if filtered else "",
            data.get("filter", "all") if filtered else "all",
            data.get("column_filters", {}) if filtered else {},
            field,
            direction,
            reviewing=reviewing,
            version_state=ver.state,
            package=rule.package,
        )
        warehouse = db.get(Warehouse, batch.warehouse)
        market = market_key(warehouse.market)
        if field:
            label = next(label for key, label, _ in COLUMNS if key == field)
            order = label + " · " + ("降序" if direction == "desc" else "升序")
        else:
            order = "复审优先顺序" if reviewing else "计划原顺序"
        market_tag = market + "_" if market in MARKET_NAMES else ""
        snap = db.get(Snapshot, ver.snapshot_id) if ver.snapshot_id else None
        job = Job(
            id=uid(),
            kind="export",
            user_id=user.id,
            warehouse=batch.warehouse,
            payload={
                "batch_id": batch.id,
                "version_id": ver.id,
                "filtered": filtered,
                "items": deepcopy(rows),
                "rule_package": deepcopy(rule.package),
                "filename": f"计划审核_{market_tag}{batch.number}_V{ver.seq}_{'筛选结果' if filtered else '完整版本'}.xlsx",
                "metadata": {
                    "市场": MARKET_NAMES.get(market, warehouse.market),
                    "市场编码": warehouse.market,
                    "仓库": warehouse.name,
                    "仓库编码": warehouse.code,
                    "批次": batch.number,
                    "计划周期": batch.period,
                    "计划周期说明": plan_access.batch_json(db, batch)["period_info"]["label"],
                    "筛选条件": json.dumps(
                        {
                            "q": data.get("q", ""),
                            "filter": data.get("filter", "all"),
                            "columns": data.get("column_filters", {}),
                        },
                        ensure_ascii=False,
                    )
                    if filtered
                    else "完整版本",
                    "排序": order,
                    "版本": ver.seq,
                    "版本状态": ver.state,
                    "导出范围": "筛选结果" if filtered else "完整版本",
                    "规则版本": ver.rule_id,
                    "审核标准名称": rule.name,
                    "数据快照": ver.snapshot_id,
                    "数据快照名称": snap.name if snap else None,
                    "计划自带基础数据行数": sum(bool(row["input"].get("reference_origin")) for row in rows),
                    "来源修订号": ver.revision,
                    "导出人": user.name,
                    "导出时间": now(),
                    "精度版本": rule.package["precision_version"],
                    "数据日期": snap.as_of if snap else None,
                    "来源口径": snap.basis if snap else None,
                    "规则参数": json.dumps(
                        {k: v for k, v in rule.package.items() if k != "master_data"}, ensure_ascii=False
                    ),
                    "标准物料数": len((rule.package.get("master_data") or {}).get("items", {})),
                    "提交计算时间": ver.submitted_at or ver.created_at,
                },
            },
        )
        from ..export_layout import export_layout_reference

        job.payload["layout"] = export_layout_reference(db, ver, batch.warehouse, snap)
        if rule.package.get("model") == "V4":
            from ..plan_values import export_reference, reference
            from ..plan_reference_excel import catalog_reference
            job.payload["catalog"] = catalog_reference(db, ver.items, batch.warehouse, rule.package, batch_id=batch.id)
            job.payload["plan_reference"] = export_reference(rows, reference(db, rule.package.get("v4_source")))
        if ver.state == "RETURNED":
            returned = db.scalar(
                select(Audit)
                .where(Audit.version_id == ver.id, Audit.action == "退回修改")
                .order_by(Audit.created_at.desc())
                .limit(1)
            )
            if returned and returned.detail.get("reason"):
                job.payload["metadata"]["整单退回备注"] = returned.detail["reason"]
        if snap:
            job.payload["net_mode"] = snap.net_mode
        if ver.reviewer_name:
            job.payload["metadata"]["复审负责人"] = ver.reviewer_name
        from ..exporting import execution_basis

        job.payload["execution"] = execution_basis(ver.state, ver.items, batch.current_id == ver.id)
        # Keep the report as of the request even when its worker runs after another review.
        cutoff = db.execute(
            select(Audit.created_at, Audit.id)
            .where(Audit.batch_id == batch.id)
            .order_by(Audit.created_at.desc(), Audit.id.desc())
            .limit(1)
        ).first()
        job.payload["activity_until"] = list(cutoff) if cutoff else ["", ""]
        job.payload["activity_lang"] = "en" if data.get("lang") == "en" else "zh-CN"
        if ver.state == "PARTIALLY_APPROVED":
            job.payload["filename"] = "历史结案（旧规则）_" + job.payload["filename"]
        db.add(job)
        audit(
            db,
            user,
            "创建导出",
            batch.warehouse,
            batch.id,
            ver.id,
            job_id=job.id,
            rows=len(rows),
            filtered=filtered,
            material_rows=rows,
        )
        return {"id": job.id}

    return once(db, user, request, data, do)
