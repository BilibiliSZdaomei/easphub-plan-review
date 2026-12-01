"""Versioned source sheets. A row ID is stable across edits, copies and Excel round trips."""
from collections import defaultdict, deque
from copy import deepcopy
from datetime import date, time
from io import BytesIO
import math
import re
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import select

from .adapters import MAX_BYTES, MAX_ROWS
from .db import RuleCatalog, uid


CATALOG_NAMES = {'maintenance': '保养件清单', 'fluids': '油液清单', 'accessories': '用品精品清单'}
CATALOG_COLUMNS = {
    'maintenance': ('物料描述', '项目', '保养里程', '保养周期', '备注'),
    'fluids': ('SKU', '物料描述', 'Desc.', 'General for DMI model', 'General for EV model',
               'General for DENZA Z9GT DMI', 'General for DENZA Z9GT EV', 'DENZA Z',
               'BAO5', 'SHARK', '是否启用', '备注', '采购渠道', '备注1'),
    'accessories': ('物料编码', '备件名称 英文', '当地物料编码', '单位', '是否危险品', '是否订购',
                    '订单类型', 'DMS备件名称', '手册编号', '适用车系', '服务范围', '最小包装数',
                    '所属地区', '备件分类', '备件类型'),
}
DESCRIPTIONS = {'maintenance': '物料描述', 'fluids': '物料描述', 'accessories': '备件名称 英文'}
INVALID_XML = re.compile(r'[\x00-\x08\x0B\x0C\x0E-\x1F\uD800-\uDFFF\uFFFE\uFFFF]')


def initialized_sheets(db, rule_id):
    return set(db.scalars(select(RuleCatalog.kind).where(RuleCatalog.rule_id == rule_id)))


def has_sheets(db, rule_id):
    return set(CATALOG_NAMES) <= initialized_sheets(db, rule_id)


def read_sheets(db, rule_id):
    sheets = {key: [] for key in CATALOG_NAMES}
    for sheet in db.scalars(select(RuleCatalog).where(RuleCatalog.rule_id == rule_id)):
        sheets[sheet.kind] = [row['values'] for row in sheet.rows]
    return sheets


def clone_sheets(db, source_id, target_id):
    for sheet in db.scalars(select(RuleCatalog).where(RuleCatalog.rule_id == source_id)):
        db.add(RuleCatalog(rule_id=target_id, kind=sheet.kind,
                           columns=list(sheet.columns), rows=deepcopy(sheet.rows)))


def sheet_data(db, rule_id, kind):
    sheet = db.get(RuleCatalog, (rule_id, kind))
    return (sheet.columns, sheet.rows) if sheet else (list(CATALOG_COLUMNS[kind]), [])


def save_sheet(db, rule_id, kind, columns, rows):
    sheet = db.get(RuleCatalog, (rule_id, kind))
    if sheet is None:
        db.add(RuleCatalog(rule_id=rule_id, kind=kind, columns=list(columns), rows=rows))
    else:
        sheet.columns = list(columns)
        sheet.rows = rows


def replace_sheet(db, rule_id, kind, columns, values):
    _, old = sheet_data(db, rule_id, kind)
    rows, _ = reconcile(kind, old, values)
    save_sheet(db, rule_id, kind, columns, rows)


def cell_value(value):
    if value is None or value == '':
        return None
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, bool) or type(value) is int:
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, str) and len(value) <= 32767 and not INVALID_XML.search(value):
        return value
    raise ValueError('单元格含无法保存到 Excel 的值')


def checked_values(kind, columns, values):
    if not isinstance(values, dict) or set(values) - set(columns):
        raise ValueError('数据含有当前清单以外的列')
    cleaned = {column: cell_value(values.get(column)) for column in columns}
    desc = cleaned[DESCRIPTIONS[kind]]
    if not isinstance(desc, str) or not desc.strip():
        raise ValueError('请填写' + DESCRIPTIONS[kind])
    return cleaned


def parse_sheet(blob, kind):
    if kind not in CATALOG_NAMES or len(blob) > MAX_BYTES:
        raise ValueError('请选择 20 MiB 以内的清单工作簿')
    try:
        with ZipFile(BytesIO(blob)) as archive:
            entries = archive.infolist()
            if len(entries) > 5000 or sum(e.file_size for e in entries) > 250 * 1024**2:
                raise ValueError('工作簿过大')
        wb = load_workbook(BytesIO(blob), read_only=True, data_only=True, keep_links=False)
        try:
            title = CATALOG_NAMES[kind]
            if title in wb.sheetnames:
                sheet = wb[title]
            elif len(wb.worksheets) == 1 and wb.worksheets[0].title not in CATALOG_NAMES.values():
                sheet = wb.worksheets[0]
            else:
                raise ValueError('工作簿缺少' + title)
            if (sheet.max_column or 0) > 100 or (sheet.max_row or 0) > MAX_ROWS + 1:
                raise ValueError('清单超过 10000 行或 100 列')
            it = iter(sheet.values)
            columns = [str(x).strip() if x is not None else '' for x in next(it, ())]
            while columns and not columns[-1]:
                columns.pop()
            missing = [c for c in CATALOG_COLUMNS[kind] if c not in columns]
            if missing:
                raise ValueError('缺少清单列：' + '、'.join(missing))
            if '' in columns or len(set(columns)) != len(columns):
                raise ValueError('清单表头包含空白或重名列')
            rows = []
            for lineno, row in enumerate(it, 2):
                if lineno > MAX_ROWS + 1 or len(row) > 100:
                    raise ValueError('清单超过 10000 行或 100 列')
                if any(v is not None for v in row[len(columns):]):
                    raise ValueError(f'第 {lineno} 行有数据缺少表头')
                if not any(v is not None and v != '' for v in row):
                    continue
                try:
                    rows.append(checked_values(kind, columns, dict(zip(columns, row))))
                except ValueError as exc:
                    raise ValueError(f'第 {lineno} 行：{exc}') from exc
            return columns, rows
        finally:
            wb.close()
    except (BadZipFile, InvalidFileException, KeyError, ParseError, OSError, IndexError, EOFError) as exc:
        raise ValueError('无法读取 Excel 工作簿') from exc


def matching_rows(rows, query):
    term = query.strip().casefold()
    if not term:
        return rows
    return [row for row in rows if any(term in str(value).casefold()
                                       for value in row['values'].values() if value is not None)]


def row_changes(before, after):
    """Keep sheet order and distinguish duplicate SKUs by the persistent row ID."""
    remaining = {row['id']: (n, row) for n, row in enumerate(before, 2)}
    for line, row in enumerate(after, 2):
        source = remaining.pop(row['id'], None)
        if source is None:
            yield 'added', line, row, []
            continue
        left, right = source[1]['values'], row['values']
        fields = []
        for column in dict.fromkeys((*left, *right)):
            old, new = left.get(column), right.get(column)
            if old != new or type(old) is not type(new):
                fields.append({'column': column, 'before': old, 'after': new})
        if fields:
            yield 'updated', line, row, fields
    for line, row in remaining.values():
        yield 'removed', line, row, []


def change_detail(kind, line, row, fields):
    values = row['values']
    identity = CATALOG_COLUMNS[kind][0]
    return {'id': row['id'], 'line': line, 'code': values.get(identity) if identity != DESCRIPTIONS[kind] else None,
            'description': values.get(DESCRIPTIONS[kind]), 'fields': fields}


def reconcile(kind, old_rows, values, *, include_details=False):
    # Prefer an exact match, then the material identity, including repeated material codes.
    # Two passes ensure a changed duplicate cannot consume another row's exact match.
    key = CATALOG_COLUMNS[kind][0]
    exact = defaultdict(deque)
    keys = defaultdict(deque)

    def identity(row):
        return str(row.get(key) or row.get(DESCRIPTIONS[kind]) or '').strip().casefold()

    def fields(row):
        return tuple(sorted((k, type(v).__name__, v) for k, v in row.items() if v is not None))

    for old in old_rows:
        exact[fields(old['values'])].append(old)
        keys[identity(old['values'])].append(old)
    linked, used = [], set()
    for row in values:
        candidates = exact.get(fields(row))
        old = candidates.popleft() if candidates else None
        linked.append(old)
        if old:
            used.add(old['id'])
    result = []
    for row, old in zip(values, linked):
        if old is None:
            candidates = keys[identity(row)]
            while candidates and candidates[0]['id'] in used:
                candidates.popleft()
            if candidates:
                old = candidates.popleft()
                used.add(old['id'])
        result.append({'id': old['id'] if old else uid(), 'values': row})
    diff = {'total': len(result), 'added': 0, 'updated': 0, 'removed': 0, 'samples': []}
    if include_details:
        diff['changes'] = {'added': [], 'updated': [], 'removed': []}
    for action, line, row, fields in row_changes(old_rows, result):
        diff[action] += 1
        if action != 'removed' and len(diff['samples']) < 10:
            diff['samples'].append({'id': None if action == 'added' else row['id'], 'values': row['values']})
        if include_details:
            diff['changes'][action].append(change_detail(kind, line, row, fields))
    return result, diff


def export_sheet(kind, columns, rows):
    wb = Workbook()
    sheet = wb.active
    sheet.title = CATALOG_NAMES[kind]
    sheet.freeze_panes = 'B2'
    sheet.append(columns)
    for i, cell in enumerate(sheet[1], 1):
        cell.data_type = 's'
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='365D83')
        sheet.column_dimensions[get_column_letter(i)].width = 38 if cell.value == DESCRIPTIONS[kind] else max(16, len(cell.value) + 2)
    for n, row in enumerate(rows, 2):
        for i, column in enumerate(columns, 1):
            value = row['values'].get(column)
            cell = sheet.cell(n, i, value)
            if isinstance(value, str):
                cell.data_type = 's'
    sheet.auto_filter.ref = sheet.dimensions
    stream = BytesIO()
    wb.save(stream)
    wb.close()
    return stream.getvalue()
