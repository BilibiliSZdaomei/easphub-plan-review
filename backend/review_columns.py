"""Use the same workbook columns as export when presenting a saved plan."""
from datetime import date
from functools import lru_cache
from pathlib import Path
import re

from .adapters import plan_header
from .export_layout import INDICATORS, export_layout_reference, select_layout, standard_layout
from .v4 import has_indicators
from .periods import period_info, previous_sales_months
from .rules import is_v3_1130
from .workbook_language import HEADERS


@lru_cache(maxsize=24)
def _source_headers(directory, file_id, digest, sheet, kind, mapping, stamp):
    ref = {'file_id':file_id, 'sha256':digest, 'sheet':sheet, 'format':kind, 'mapping':dict(mapping)}
    layout, _, _, original = select_layout({'layout':ref}, Path(directory), kind.startswith('v3'), kind=='v2')
    return tuple((c.field, _header_title(c)) for c in layout.columns) if original else ()


def _month_sources(items):
    sources = set()
    previous = None
    for row in items:
        labels = row['input'].get('month_labels') or ()
        if len(labels) == 6 and labels != previous:
            previous = labels
            sources.add(tuple(map(str, labels)))
            if len(sources) > 1:
                break  # Mixed historical headers have no single calendar.
    return sources


def _month_headers(items, period, snapshot_rows=None):
    sources = snapshot_rows.project(_month_sources) if snapshot_rows else _month_sources(items)
    if len(sources) == 1:
        labels = next(iter(sources))
        if not all(re.fullmatch(r'第[1-6]月销量.*', s) for s in labels):
            return labels
    if len(sources) <= 1 and period_info(period, strict=False)['start']:
        return tuple(month+' 销量' for month in previous_sales_months(period))
    # A mixed historical plan has no single set of calendar months.
    return ()


def _month_title(value):
    text = str(value)
    match = re.fullmatch(r'(\d{4})-(\d\d)-\d\d(?: 00:00:00)?', text)
    if match:
        return match[1][2:]+'/'+match[2]  # The source workbook displays these dates as yy/mm.
    return text


def _header_title(column):
    value = column.header
    if not isinstance(value,date):
        return str(plan_header(value))
    fmt = str(column.header_style[4]) if column.header_style else 'yy/mm'
    pattern = re.sub(r'\[[^\]]*\]|["\\]', '', fmt).lower()
    tokens = {'yyyy':str(value.year),'yy':f'{value.year%100:02}','mm':f'{value.month:02}',
              'm':str(value.month),'dd':f'{value.day:02}','d':str(value.day)}
    if re.fullmatch(r'[ymd/ .年月日-]+',pattern):
        return re.sub(r'yyyy|yy|mm|m|dd|d',lambda match:tokens[match[0]],pattern)
    return _month_title(value)


def review_columns(db, batch, version, rule, snapshot, files, columns, snapshot_rows=None):
    types = {key:kind for key, _, kind in columns}
    kind = 'v4' if rule.package.get('model')=='V4' else 'v3_1130' if is_v3_1130(rule.package) else 'v3' if rule.package.get('model')=='V3' else 'v2'
    indicators = has_indicators(rule.package)
    template = [(c.field, _header_title(c)) for c in standard_layout(kind, indicators).columns]
    reference = export_layout_reference(db, version, batch.warehouse, snapshot, snapshot_rows)
    original = ()
    file_id = reference.get('file_id', '')
    source_kind = reference.get('format')
    if re.fullmatch(r'[0-9a-f]{32}\.xlsx', file_id) and (
            source_kind == kind or (kind == 'v2' and source_kind == 'legacy')):
        try:
            from .file_store import stored_path
            stamp = stored_path(files/file_id).stat()
        except OSError:
            pass
        else:
            mapping = tuple(sorted((reference.get('mapping') or {}).items()))
            original = _source_headers(str(files), file_id, reference['sha256'], reference.get('sheet'),
                                       source_kind, mapping, (stamp.st_size, stamp.st_mtime_ns))
    months = _month_headers(version.items, batch.period, snapshot_rows)
    result = {}
    original_fields = {key for key,_ in original}
    for key, title in (*original, *template):
        if key not in types or key in result or (key in INDICATORS and not indicators):
            continue
        if key.startswith('month') and months and key not in original_fields:
            title = _month_title(months[int(key[5:])])
        english = HEADERS.get(title)
        if not english and re.fullmatch(r'\d{4}-\d{2} 销量',title):
            english = title[:7]+' sales'
        result[key] = {'key':key,'label':title,'type':types[key],'sheet':True,'english':english}
    if kind == 'v4' or getattr(version, 'seq', 1) > 1:
        keys = ('adjusted_plan','adjusted_air')
        titles = {c.field: _header_title(c) for c in standard_layout('v4').columns}
        for key in keys:
            result[key] = {'key':key, 'label':titles[key], 'type':types[key],
                           'sheet':True, 'english':HEADERS[titles[key]]}
        order = [key for key in result if key not in keys[1:]]
        i = order.index('adjusted_plan') + 1
        order[i:i] = keys[1:]
        result = {key:result[key] for key in order}
    if indicators:
        order = [key for key in result if key not in INDICATORS]
        for key, anchor in INDICATORS.items():
            order.insert(order.index(anchor) + 1, key)
        result = {key:result[key] for key in order}
    other_basis = 'net_supply_before_plan' if kind in ('v3_1130','v4') else 'open_order_net_qty'
    for key, label, data_type in columns:
        if key in INDICATORS and not indicators:
            continue
        if kind != 'v4' and key == 'adjusted_air':
            continue
        if key not in result and key != other_basis:
            result[key] = {'key':key,'label':label,'type':data_type,'sheet':False}
    return list(result.values())
