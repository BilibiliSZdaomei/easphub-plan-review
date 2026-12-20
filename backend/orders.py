"""Order execution against immutable releases. Never write back to the review."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils import get_column_letter
from sqlalchemy import select, func

from . import air_review, releases
from .db import Batch, Version, uid
from .exceptions import demand
from .governance import effective_input
from .material_tags import material_tags
from .models import OrderEntry, OrderRound, Rule
from .numbers import serial
from .quantity_review import unit
from .transport import transport_quantities

CHANGED = "下单记录有更新，请刷新后核对剩余数量"
FIELDS = ("pending", "partial", "done", "unknown", "invalid", "zero")


def authorized(version):
    for row in version.items:
        if releases.status(row) in releases.APPROVED:
            item = effective_input(row)
            yield row["id"], item, transport_quantities(item)


def state(amounts, used, verified):
    if None in amounts:
        return "invalid"
    if not any(amounts):
        return "zero"
    if tuple(used) == amounts:
        return "done"
    if not verified:
        return "unknown"
    return "partial" if any(used) else "pending"


def start_round(db, version):
    """Called in the same transaction as a release. Pre-upgrade rounds have no marker."""
    counts = Counter(state(amounts, (0, 0), True) for _, _, amounts in authorized(version))
    db.add(OrderRound(version_id=version.id, revision=0, verified=True, counts=dict(counts)))


def headers(db, batch_ids):
    # Queue reads never load version.items or the history of individual purchases.
    result = defaultdict(list)
    ids = list(batch_ids)
    for start in range(0, len(ids), 500):
        query = (
            select(Version.batch_id, Version.id, Version.seq, Version.state, Version.finalized_at,
                   Version.row_counts, OrderRound)
            .join(Batch, Batch.id == Version.batch_id)
            .outerjoin(OrderRound, OrderRound.version_id == Version.id)
            .where(Version.batch_id.in_(ids[start:start + 500]),
                   (Version.state == releases.SPLIT) |
                   ((Version.state == "APPROVED") & (Version.id == Batch.current_id)))
            .order_by(Version.seq.desc())
        )
        for bid, vid, seq, status, at, summary, marker in db.execute(query):
            summary = summary or {}
            total = summary.get("review_approved", 0) + summary.get("review_exception", 0)
            if status != releases.SPLIT and total != summary.get("total"):
                continue
            counts = marker.counts if marker else {"unknown": total}
            result[bid].append(dict(id=vid, seq=seq, at=at, total=sum(counts.values()),
                                    revision=marker.revision if marker else 0,
                                    verified=bool(marker and marker.verified),
                                    **{k: counts.get(k, 0) for k in FIELDS}))
    return result


def stamp(rounds):
    return sha256("|".join(f"{r['id']}:{r['revision']}" for r in rounds).encode()).hexdigest()[:20]


def summary(rounds):
    return dict(stamp=stamp(rounds), latest=rounds[0],
                **{k: sum(r[k] for r in rounds) for k in (*FIELDS, "total")})


def attach(db, rows):
    groups = headers(db, (b["id"] for b in rows if b["has_release"]))
    for b in rows:
        if rounds := groups.get(b["id"]):
            b["orders"] = summary(rounds)


def entries(db, vid, lock=False):
    query = select(OrderEntry).where(OrderEntry.version_id == vid).order_by(OrderEntry.seq.desc())
    return list(db.scalars(query.with_for_update() if lock else query))


def balances(events):
    undone = {e.reverses for e in events if e.reverses}
    used = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for e in events:
        if e.kind == "record" and e.id not in undone:
            for item in e.lines:
                value = used[item["id"]]
                value[0] += Decimal(item["sea"])
                value[1] += Decimal(item["air"])
    return used


def material_rows(version, events, verified):
    used = balances(events)
    source_rows = {r["id"]: r for r in version.items}
    for rid, item, amounts in authorized(version):
        consumed = used[rid]
        status = state(amounts, consumed, verified)
        sea, air = amounts
        yield {
            "air_check": air_review.evidence(source_rows[rid]),
            "id": rid, "code": item["material_code"], "name": item.get("material_name") or "",
            "unit": unit(item), "state": status, "sea": serial(sea), "air": serial(air),
            "ordered_sea": serial(consumed[0]), "ordered_air": serial(consumed[1]),
            "left_sea": serial(sea - consumed[0]) if sea is not None else None,
            "left_air": serial(air - consumed[1]) if air is not None else None,
        }


def release_version(db, batch, vid):
    version = db.get(Version, vid)
    demand(version and version.batch_id == batch.id and releases.round_can_release(version, batch.current_id),
           "未找到该版放行记录", 404)
    return version


def detail(db, batch, user, vid):
    rounds = headers(db, [batch.id])[batch.id]
    demand(rounds, "计划尚未放行", 404)
    if not vid:
        vid = next((r["id"] for r in rounds if r["pending"] or r["partial"]), rounds[0]["id"])
    current = next((r for r in rounds if r["id"] == vid), None)
    demand(current, "未找到该版放行记录", 404)
    version = release_version(db, batch, vid)
    events = entries(db, vid)
    rows = list(material_rows(version, events, current["verified"]))
    counts = Counter(r["state"] for r in rows)
    current.update(total=len(rows), **{k: counts[k] for k in FIELDS})
    history = [dict(id=e.id, seq=e.seq, kind=e.kind, actor=e.actor_name, at=e.created_at,
                    date=e.order_date.isoformat() if e.order_date else None, reference=e.reference,
                    note=e.note, reverses=e.reverses, lines=e.lines) for e in events]
    return dict(version_id=vid, number=batch.number, title=batch.title, can_edit=user.id == batch.owner,
                rounds=rounds, rows=rows, history=history, totals=summary(rounds))


def requested_lines(rows, choices):
    by_id = {r["id"]: r for r in rows}
    seen = set()
    result = []
    demand(0 < len(choices) <= 10000, "请勾选已下单的物料")
    for choice in choices:
        rid = choice.id
        demand(rid in by_id and rid not in seen, "物料重复或不属于该放行版本")
        seen.add(rid)
        row = by_id[rid]
        demand(row["state"] in ("pending", "partial", "unknown"), "所选行没有可登记的数量", 409)
        sea, air = Decimal(choice.sea), Decimal(choice.air)
        demand(sea > 0 or air > 0, "每个物料至少登记一种运输方式的数量")
        demand(sea <= Decimal(row["left_sea"]) and air <= Decimal(row["left_air"]),
               "本次登记超过剩余海运量或空运量，请重新核对", 409)
        result.append(dict(id=rid, code=row["code"], unit=row["unit"], sea=serial(sea), air=serial(air)))
        if choice.erp_line.strip():
            result[-1]["erp_line"] = choice.erp_line.strip()
    return result


def check_duplicates(db, batch, data, lines, events):
    from fastapi import HTTPException
    reference = data.reference.strip().lower()
    if reference:
        records = db.scalars(select(OrderEntry).join(Version, Version.id == OrderEntry.version_id)
                             .join(Batch, Batch.id == Version.batch_id)
                             .where(Batch.warehouse == batch.warehouse, OrderEntry.kind == "record",
                                    func.lower(func.trim(OrderEntry.reference)) == reference)
                             .with_for_update()).all()
        undone = set()
        for start in range(0, len(records), 500):
            ids = [r.id for r in records[start:start+500]]
            undone.update(db.scalars(select(OrderEntry.reverses)
                                     .where(OrderEntry.reverses.in_(ids)).with_for_update()))
    else:
        demand(not any(r.get("erp_line") for r in lines), "填写 ERP 行号时请同时填写单号")
        records = [e for e in events if e.kind=="record" and not e.reference and e.order_date==data.order_date]
        undone = {e.reverses for e in events if e.reverses}

    def modes(row):
        for side in ("sea", "air"):
            qty = Decimal(row[side])
            if qty > 0:
                yield (row["code"].strip().casefold(), row["unit"], side), qty

    prior = defaultdict(list)
    for record in records:
        if record.id not in undone:
            for row in record.lines:
                for key, qty in modes(row):
                    prior[key].append((row.get("erp_line", "").casefold(), qty))
    duplicates = []
    for row in lines:
        current = row.get("erp_line", "").casefold()
        for key, qty in modes(row):
            by_line = bool(current and any(old == current for old, _ in prior[key]))
            by_qty = any((not old or not current) and qty == used for old, used in prior[key])
            if by_line or by_qty:
                duplicates.append(dict(code=row["code"], match="line" if by_line else "quantity", side=key[-1]))
                row["confirmed_split"] = True
                break
    if duplicates and not (data.confirm_duplicate and data.note.strip()):
        codes = "、".join(item["code"] for item in duplicates[:5])
        raise HTTPException(409, {"code":"duplicate_order","count":len(duplicates), "matches":duplicates[:5],
            "message":"疑似重复登记 · " + codes + "。请核对单号和行号，分批登记请填写备注并确认。"})


def change(db, user, batch, data):
    """Batch lock protects new markers too. The version revision belongs to review only."""
    demand(batch.owner == user.id, "仅计划创建人可登记或撤销下单", 403)
    vid = data.version_id
    version = release_version(db, batch, vid)
    marker = db.scalar(select(OrderRound).where(OrderRound.version_id == vid).with_for_update())
    if not marker:
        marker = OrderRound(version_id=vid, revision=0, verified=False, counts={})
        db.add(marker)
    demand(marker.revision == data.revision, CHANGED, 409)
    events = entries(db, vid, lock=True)
    entry = OrderEntry(id=uid(), version_id=vid, seq=marker.revision + 1, kind=data.kind,
                       actor_id=user.id, actor_name=user.name, lines=[], note=data.note)
    if data.kind == "record":
        local = timezone(timedelta(minutes=data.offset_minutes))
        demand(data.order_date and data.order_date <= datetime.now(local).date(),
               "请核对下单日期")
        if version.finalized_at:
            earliest = datetime.fromisoformat(version.finalized_at).astimezone(local).date()
            demand(data.order_date >= earliest, "下单日期早于本次放行，请核对")
        rows = material_rows(version, events, marker.verified)
        entry.lines = requested_lines(rows, data.lines)
        check_duplicates(db, batch, data, entry.lines, events)
        entry.order_date = data.order_date
        entry.reference = data.reference
    elif data.kind == "undo":
        original = next((e for e in events if e.id == data.record_id and e.kind == "record"), None)
        demand(original and not any(e.reverses == original.id for e in events), "该记录不存在或已撤销", 409)
        demand(data.note, "请说明撤销原因")
        entry.reverses = original.id
    else:
        demand(not marker.verified, "本版已核对", 409)
        demand(data.confirm_remaining, "请先核对已下单数量")
        marker.verified = True
    marker.revision += 1
    counts = Counter(row["state"] for row in material_rows(version, [entry, *events], marker.verified))
    marker.counts = dict(counts)
    db.add(entry)
    db.flush()
    return dict(id=entry.id, revision=marker.revision, count=len(entry.lines))


def pending_excel(db, batch, expected, vid, lang):
    rounds = headers(db, [batch.id])[batch.id]
    demand(rounds and stamp(rounds) == expected, CHANGED, 409)
    book = Workbook(write_only=True)
    en = lang == "en"
    sheet = book.create_sheet("To order" if en else "待下单")
    sheet.freeze_panes = "E2"
    for i, width in enumerate((28, 17, 15, 23, 40, 14, 18, 18, 16, 16, 17, 17, 30, 18, 24, 38, 30), 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    header = (["Plan", "Warehouse", "Release", "Material", "Description", "Unit", "Sea to order",
               "Air to order", "Sea released", "Air released", "Sea ordered", "Air ordered", "Released (UTC)",
               "Material tags"]
              if en else ["计划编号", "仓库", "放行版本", "物料号", "物料名称", "单位", "待下单海运量",
                          "待下单空运量", "核准海运量", "核准空运量", "已下单海运量", "已下单空运量", "放行时间（UTC）",
                          "特殊物料标签"])
    header[-1:-1] = ["Air allowed","Source","Air check"] if en else ["是否可以空运","限制来源","空运核实"]
    chosen = [r for r in rounds if (not vid or r["id"] == vid) and r["verified"] and (r["pending"] or r["partial"])]
    demand(chosen, "没有可导出的待下单物料", 409)
    sheet.append(header)
    for info in chosen:
        version = release_version(db, batch, info["id"])
        package = db.get(Rule, version.rule_id).package
        sources = {r["id"]: r for r in version.items}
        for row in material_rows(version, entries(db, version.id), True):
            if row["state"] not in ("pending", "partial"):
                continue
            values = [batch.number, batch.warehouse, version.seq, row["code"], row["name"], row["unit"]]
            values.extend(Decimal(row[k]) for k in ("left_sea", "left_air", "sea", "air", "ordered_sea", "ordered_air"))
            values.extend((version.finalized_at, *air_review.evidence(sources[row["id"]], en), "、".join(material_tags(sources[row["id"]], package))))
            cells = []
            for value in values:
                if isinstance(value, str):
                    cell = WriteOnlyCell(sheet, value=ILLEGAL_CHARACTERS_RE.sub("", value))
                    cell.data_type = "s"
                    cells.append(cell)
                else:
                    cells.append(value)
            sheet.append(cells)
    out = BytesIO()
    book.save(out)
    scope = "V" + str(chosen[0]["seq"]) if vid else "All"
    return out.getvalue(), scope
