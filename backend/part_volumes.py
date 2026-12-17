"""Look up unit volumes effective on a plan date, in cubic centimetres."""
import csv
from decimal import Decimal, InvalidOperation

from sqlalchemy import and_, func, select

from .models import PartVolume
from .numbers import serial


def material_key(value):
    return str(value or '').strip().casefold()


def positive_volume(value):
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount <= 0 or amount.adjusted() not in range(-24, 13):
        return None
    return amount if len(serial(amount)) <= 64 else None


def dms_volume(row):
    """Shared DMS unit volume for the library and the existing CSV importer."""
    volume = positive_volume(row.get('体积'))
    if volume is not None:
        return volume, 'volume'
    length, width, height = (positive_volume(row.get(k)) for k in ('长(cm)', '宽(cm)', '高(cm)'))
    if length and width and height:
        volume = positive_volume(length * width * height)
    return volume, 'dimensions'


def read_volume_master(stream):
    reader = csv.DictReader(stream)
    headers = set(reader.fieldnames or ())
    compact = '单件体积(cm³)' in headers
    dimensions = ('长(cm)', '宽(cm)', '高(cm)')
    if '物料编码' not in headers or not compact and not {'体积', *dimensions} <= headers:
        raise ValueError('请使用欧洲 DMS 物料 CSV，或包含物料编码、单件体积(cm³)的 CSV')
    records = {}
    read = 0
    for read, row in enumerate(reader, 1):
        code = str(row['物料编码'] or '').strip()
        key = material_key(code)
        if not key:
            continue
        if len(key) > 255:
            raise ValueError(f'第 {read + 1} 行物料号过长')
        if compact:
            volume = positive_volume(row['单件体积(cm³)'])
            source = 'dimensions' if row.get('取值依据') == '长宽高' else 'volume'
        else:
            volume, source = dms_volume(row)
        if volume is None:
            continue
        previous = records.get(key)
        if previous and previous[1] != volume:
            raise ValueError(f'同一物料号存在不同的单件体积，第 {read + 1} 行 · {code}')
        if previous is None or previous[2] == 'dimensions' and source == 'volume':
            records[key] = (code, volume, source)
    if not records:
        raise ValueError('文件中没有有效的单件体积')
    return records, read


def import_volumes(db, records, effective_on):
    """One transaction per source. Re-importing identical facts is a no-op."""
    table = PartVolume.__table__
    existing = dict(db.execute(select(table.c.material_key, table.c.unit_cm3)
                               .where(table.c.effective_on == effective_on)).all())
    additions = []
    for key, (code, amount, source) in records.items():
        if key in existing:
            if Decimal(existing[key]) != amount:
                raise ValueError(f'{code} 在 {effective_on} 已有不同体积，请核对主数据日期')
        else:
            additions.append(dict(material_key=key, effective_on=effective_on, unit_cm3=serial(amount), source=source))
    for i in range(0, len(additions), 500):
        db.execute(table.insert(), additions[i:i + 500])
    return len(additions)


def volumes_as_of(db, codes, effective_on):
    keys = sorted({material_key(code) for code in codes if code})
    result = {}
    table = PartVolume.__table__
    for i in range(0, len(keys), 500):
        latest = (select(table.c.material_key, func.max(table.c.effective_on).label('date'))
                  .where(table.c.material_key.in_(keys[i:i + 500]), table.c.effective_on <= effective_on)
                  .group_by(table.c.material_key).subquery())
        query = select(table.c.material_key, table.c.unit_cm3, table.c.effective_on).join(latest, and_(
            table.c.material_key == latest.c.material_key, table.c.effective_on == latest.c.date))
        for key, amount, day in db.execute(query):
            result[key] = (Decimal(amount), day)
    return result
