"""Publish only changed DMS facts. Warehouse rules and V4 lookups stay independent."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from .db import PartVolume, audit, begin_report_snapshot
from .dms_source import ORG, Source, unpack
from .exceptions import demand
from .markets import EUROPE
from .models import DmsEdition, DmsItem
from .rules import fingerprint


def head(db, day=None):
    query = select(DmsEdition).order_by(DmsEdition.revision.desc()).limit(1)
    if day:
        query = query.where(DmsEdition.effective_on <= day)
    return db.scalar(query)


def edition_data(edition):
    return dict(revision=edition.revision, effective_on=edition.effective_on.isoformat(),
                filename=edition.filename, published_at=edition.published_at,
                published_by=edition.published_by, **edition.summary)


def visible(revision):
    return and_(DmsItem.revision <= revision, or_(DmsItem.until.is_(None), DmsItem.until > revision))


MEASUREMENTS = {"最小包装数", "包装后重量", "净重量", "长(cm)", "宽(cm)", "高(cm)", "体积", "加急系数", "小额订单加价系数"}


def same_value(field, left, right):
    if left == right:
        return True
    if field in MEASUREMENTS and left and right:
        try:
            return Decimal(left) == Decimal(right)
        except InvalidOperation:
            pass
    return False


def changed_fields(before, after):
    def variants(blob):
        return {row.get(ORG, ""): row for row in unpack(blob)}

    old, new = variants(before), variants(after)
    changes = []
    for org in sorted(old.keys() | new.keys()):
        a, b = old.get(org, {}), new.get(org, {})
        for key in sorted(a.keys() | b.keys()):
            if not same_value(key, a.get(key), b.get(key)):
                changes.append(dict(org=org, field=key, before=a.get(key, ""), after=b.get(key, "")))
    return changes


@dataclass
class Delta:
    source: Source
    base: int
    added: set
    changed: set
    volumes: list
    summary: dict
    samples: list
    conflicts: list

    def preview(self):
        report = dict(base=self.base, filename=self.source.filename, effective_on=self.source.day.isoformat(),
                      samples=self.samples, conflicts=self.conflicts[:5], **self.summary)
        return {**report, "token": fingerprint([self.source.digest, report])}


def compare(db, source):
    begin_report_snapshot(db)
    latest = head(db)
    demand(not latest or source.day >= latest.effective_on, "生效日早于现行物料库，请核对文件日期", 409)
    demand(source.day <= datetime.now(timezone.utc).date(), "生效日不能晚于今天")
    items = source.items
    existing = dict(db.execute(select(DmsItem.material_key, DmsItem.digest).where(DmsItem.until.is_(None))).all())
    added = items.keys() - existing.keys()
    # Compare raw digests first, then suppress numeric formatting differences across CSV and Excel.
    candidates = sorted(key for key in items.keys() & existing.keys() if items[key].digest != existing[key])
    changed = set()
    samples = []
    for pos in range(0, len(candidates), 400):
        query = select(DmsItem.material_key, DmsItem.payload).where(
            DmsItem.until.is_(None), DmsItem.material_key.in_(candidates[pos:pos + 400])
        ).order_by(DmsItem.material_key)
        for key, payload in db.execute(query):
            item = items[key]
            changes = changed_fields(payload, item.payload)
            if changes:
                changed.add(key)
                if len(samples) < 5:
                    samples.append(dict(code=item.code, name=item.name, changes=changes[:5]))
    for key in sorted(added)[:3]:
        samples.append(dict(code=items[key].code, name=items[key].name, changes=[]))

    # Compare with the last valid volume on this date, including prior manual entries.
    previous = {}
    stmt = select(PartVolume.material_key, PartVolume.effective_on, PartVolume.unit_cm3).where(
        PartVolume.effective_on <= source.day
    ).order_by(PartVolume.material_key, PartVolume.effective_on)
    for key, day, amount in db.execute(stmt.execution_options(yield_per=1000)):
        if key in items:
            previous[key] = (day, amount)
    conflicts, volumes = [], []
    valid = 0
    for key, item in items.items():
        if item.unit_cm3 is None:
            continue
        valid += 1
        day, amount = previous.get(key, (None, None))
        if amount is not None and Decimal(amount) == Decimal(item.unit_cm3):
            continue
        if day == source.day:
            conflicts.append(item.code)
        else:
            volumes.append(dict(material_key=key, effective_on=source.day,
                                unit_cm3=item.unit_cm3, source=item.volume_source))
    summary = dict(
        rows=source.rows, materials=len(items), total=len(existing) + len(added),
        added=len(added), changed=len(changed), unchanged=len(items) - len(added) - len(changed),
        retained=len(existing.keys() - items.keys()), valid_volumes=valid,
        new_volumes=len(volumes), conflict_count=len(conflicts),
    )
    return Delta(source, latest.revision if latest else 0, added, changed, volumes, summary, samples, conflicts)


def publish(db, user, delta, token):
    demand(token == delta.preview()["token"], "文件或物料库已变化，请重新预览", 409)
    demand(not delta.conflicts, "同一生效日已有不同的单件体积，请核对后再发布", 409)
    demand(delta.added or delta.changed or delta.volumes, "没有需要发布的变更", 409)
    rev = delta.base + 1
    edition = DmsEdition(revision=rev, effective_on=delta.source.day, filename=delta.source.filename,
                         digest=delta.source.digest, published_by=user.name, summary=delta.summary)
    try:
        # A shared revision key also serializes two publishers working from the same preview.
        db.add(edition)
        db.flush()
        keys = sorted(delta.changed | delta.added)
        for pos in range(0, len(keys), 400):
            part = keys[pos:pos + 400]
            close = [k for k in part if k in delta.changed]
            if close:
                db.execute(update(DmsItem.__table__).where(
                    DmsItem.material_key.in_(close), DmsItem.until.is_(None)
                ).values(until=rev))
            entries = []
            for key in part:
                item = delta.source.items[key]
                entries.append(dict(
                    material_key=key, revision=rev, added=key in delta.added, code=item.code, name=item.name,
                    series=item.series, grade=item.grade, hazard=item.hazard, unit_cm3=item.unit_cm3,
                    organizations=item.organizations, digest=item.digest, payload=item.payload,
                ))
            db.execute(DmsItem.__table__.insert(), entries)
        for pos in range(0, len(delta.volumes), 500):
            db.execute(PartVolume.__table__.insert(), delta.volumes[pos:pos + 500])
    except IntegrityError as exc:
        from fastapi import HTTPException
        raise HTTPException(409, "物料库或包装体积已更新，请重新预览") from exc
    result = edition_data(edition)
    audit(db, user, "发布 DMS 物料主数据", EUROPE, digest=edition.digest, **result)
    return result
