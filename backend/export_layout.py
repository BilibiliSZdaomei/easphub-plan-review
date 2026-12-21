"""Rebuild an editable business sheet from the selected version and its upload's visual layout."""
from copy import copy
from .return_feedback import history_label, note as feedback_note, review_note
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile
import hashlib
import re

from .import_excel import layout_book
from openpyxl.cell import Cell
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Font, PatternFill
from openpyxl.writer.theme import theme_xml
from openpyxl.utils import get_column_letter

from .adapters import FIELDS, PLAN_COLUMNS, REFERENCE_HEADERS, V2_HEADERS, V3_1130_HEADERS, plan_header
from .governance import effective_input
from .periods import period_info, previous_sales_months
from .template_assets import WORKBOOK_TEMPLATES, V4_1217_ASSET
from .v4 import amount, has_indicators, OPEN_SCHEMAS, TREND_RATIO, WORKBOOK_SCHEMAS


FORMATS = {**{'PLAN-' + schema: 'v4' for schema in WORKBOOK_SCHEMAS}, 'PLAN-V3-1130':'v3_1130', 'PLAN-V3': 'v3', 'PLAN-V2': 'v2', 'UK0804-v1': 'legacy'}
FIELDS_BY_HEADER = {v:k for k,v in {**FIELDS, **V2_HEADERS}.items()}
FIELDS_BY_HEADER.update({v:k for k,v in FIELDS.items()})
FIELDS_BY_HEADER.update({v:k for k,v in REFERENCE_HEADERS.items()})
FIELDS_BY_HEADER.update({'是否是重点车型':'is_key_model', '库存+在途-需求':'net_supply_before_plan',
    '销量趋势':'sales_trend', '是否可以空运':'air_allowed',
    '未来库存':'future_qty', '在库周转(月)':'on_hand_months', '补货后周转天数':'future_days',
    '建议延迟补货':'delay_replenishment', '周转预警':'turnover_warning', '下限':'lower',
    '上限':'upper', '保养件':'maintenance', '小件':'small', '计划是否合理':'quantity_status',
    '首次审批是否同意':'decision','计划备注':'reason','审批建议':'advice', '审批是否同意':'decision', '调整后计划':'adjusted_plan',
    '海运调整后数量':'adjusted_plan', '空运调整后数量':'adjusted_air',
    '调整后是否同意':'adjusted_decision', '备注':'review_note'})
FIELDS_BY_HEADER.update({v:k for k,v in V2_HEADERS.items()})
FIELDS_BY_HEADER.update({v:k for k,v in V3_1130_HEADERS.items()})
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def _layout_sources(items):
    originals, quantities = set(), set()
    for row in items:
        inp = row['input']
        for key, bucket in [('source', originals), ('plan_source', quantities)]:
            src = inp.get(key) or {}
            if src.get('job_id'):
                bucket.add((src['job_id'], src.get('sheet'), src.get('sha256'), FORMATS.get(src.get('adapter'), 'plan')))
    return originals or quantities


def export_layout_reference(db, version, warehouse, snapshot, snapshot_rows=None):
    """Capture just the identity of the source sheet at enqueue time, also for empty filters."""
    from sqlalchemy import select
    from .db import Job

    refs = snapshot_rows.project(_layout_sources) if snapshot_rows else _layout_sources(version.items)
    if len(refs) > 1:
        return {'fallback': '本版本合并了多份来源，使用统一模板', 'format': next(iter(refs))[3] if len({r[3] for r in refs}) == 1 else None, 'mixed': True}
    if refs:
        job_id, sheet, digest, kind = next(iter(refs))
    elif snapshot and snapshot.source_id and version.items:
        src = version.items[0]['input'].get('source') or {}
        job_id, sheet, digest, kind = snapshot.source_id, src.get('sheet'), None, FORMATS.get(src.get('adapter'))
        if not kind:
            return {}
    else:
        return {}
    if snapshot and snapshot.warehouse is None and job_id==snapshot.source_id:
        from .markets import EUROPE
        warehouse=EUROPE
    else:
        from .plan_sources import workbook_scope
        warehouse = workbook_scope(db, warehouse, getattr(version, 'batch_id', None), job_id)
    job = db.execute(select(Job.payload, Job.result['file_hash'].as_string()).where(
        Job.id == job_id, Job.warehouse == warehouse, Job.kind == 'import', Job.committed_id.is_not(None))).first()
    if not job or (digest and digest != job[1]):
        return {'format':kind, 'fallback':'来源记录无法核对，使用本版模板'}
    upload, stored_digest = job
    if Path(upload.get('filename','')).suffix.lower() != '.xlsx':
        return {'format':kind, 'fallback':'原导入文件没有 Excel 版式，使用本版模板'}
    return {'format':kind, 'file_id':upload['file_id'], 'sha256':digest or stored_digest, 'sheet':sheet,
            'mapping':upload.get('mapping') or {}}


@dataclass
class Column:
    index: int
    field: str
    header: object
    header_style: tuple
    row_style: tuple
    width: float | None
    hidden: bool
    formula: bool = False


@dataclass
class Layout:
    columns: list
    freeze: str | None
    header_height: float | None
    row_height: float | None
    gridlines: bool
    title: str
    default_width: float | None
    default_height: float | None
    theme: bytes | None
    indexed_colors: tuple


def cell_style(cell):
    if not getattr(cell,'has_style',False):
        return ()
    return tuple(copy(getattr(cell,k)) for k in ('font','fill','border','alignment','number_format'))


def workbook_theme(source):
    # Import only RGB swatches, never drawings, relationships or theme extensions.
    if not source: return None
    source_scheme=ET.fromstring(source).find('.//{*}clrScheme')
    standard=ET.fromstring(theme_xml)
    target_scheme=standard.find('.//{*}clrScheme')
    if source_scheme is None: return None
    for slot in target_scheme:
        color=source_scheme.find(slot.tag)
        if color is None or not len(color): continue
        rgb=color[0].get('lastClr') or color[0].get('val','')
        if re.fullmatch(r'[0-9A-Fa-f]{6}',rgb):
            existing=slot[0]
            existing.set('lastClr' if existing.tag.endswith('sysClr') else 'val',rgb)
    return ET.tostring(standard,encoding='utf-8',xml_declaration=True)


def read_layout(path, kind, sheet_name=None, mapping=None):
    with (BytesIO(path) if isinstance(path, bytes) else open(path,'rb')) as stream:
        book = layout_book(stream)
        try:
            title = sheet_name or ('计划明细' if kind == 'plan' else 'Sheet1' if kind == 'legacy' else '审核表')
            sheet = book[title]
            header, sample = sheet.iter_rows(min_row=1, max_row=2)
            labels = [plan_header(c.value) for c in header]
            month_end = labels.index('当月销量') if kind in ('v2','v3','v3_1130','v4','legacy') else -1
            if month_end != -1 and month_end < 6:
                raise ValueError('缺少月销量列')
            fields = dict(FIELDS_BY_HEADER)
            fields.update({plan_header(v):k for k,v in (mapping or {}).items()})
            # For a quantity import expose only the plan fields it was authorized to update.
            keys = [fields.get(label, label if label in FIELDS else None) for label in labels]
            if kind == 'plan':
                keys = [key if key in PLAN_COLUMNS else None for key in keys]
            else:
                for i in range(6):
                    keys[month_end-6+i] = f'month{i}'
            if 'material_code' not in keys or not {'sea_plan_qty','air_plan_qty'}.intersection(keys):
                raise ValueError('无法匹配计划列')
            with ZipFile(BytesIO(path) if isinstance(path, bytes) else path) as archive, archive.open(sheet._worksheet_path) as xml:
                widths, heights, freeze, gridlines = {}, {}, None, True
                default_width, default_height = None, None
                for _, element in ET.iterparse(xml,events=('start',)):
                    tag = element.tag.removeprefix(NS)
                    if tag == 'sheetView':
                        gridlines = element.get('showGridLines') not in ('0','false')
                    elif tag == 'pane' and element.get('state','').startswith('frozen'):
                        freeze = element.get('topLeftCell')
                    elif tag == 'sheetFormatPr':
                        if element.get('defaultColWidth'):
                            default_width=float(element.get('defaultColWidth'))
                        if element.get('defaultRowHeight'):
                            default_height=float(element.get('defaultRowHeight'))
                    elif tag == 'col':
                        width = float(element.get('width',13))
                        for j in range(int(element.get('min')),min(100,int(element.get('max')))+1):
                            widths[j] = (min(255,max(0,width)),element.get('hidden') in ('1','true'))
                    elif tag == 'row':
                        index = int(element.get('r','0'))
                        if element.get('ht'):
                            heights[index] = min(409,float(element.get('ht')))
                        if index >= 2:
                            break
            columns = []
            for i,(key,c) in enumerate(zip(keys,header),1):
                if not key: continue
                # V4 review notes come from the saved review, even on reimport of a legacy 备注 column.
                if kind == 'v4' and key == 'review_note': continue
                if c.data_type == 'f': raise ValueError('表头含公式')
                width,hidden = widths.get(i,(None,False))
                columns.append(Column(i,key,c.value,cell_style(c),cell_style(sample[i-1]),width,hidden,
                                      sample[i-1].data_type == 'f'))
            colors=tuple(book._colors) if all(re.fullmatch(r'[0-9A-Fa-f]{8}',c) for c in book._colors) else ()
            return Layout(columns,freeze,heights.get(1),heights.get(2),gridlines,title,default_width,default_height,
                          workbook_theme(book.loaded_theme), colors)
        finally:
            book.close()


@lru_cache(maxsize=6)
def standard_layout(kind, indicators=False):
    layout = read_layout(V4_1217_ASSET if indicators else WORKBOOK_TEMPLATES[kind][0], kind)
    if kind == 'v4':
        # The blank workbook ends at 计划备注. Both the saved plan view and its export
        # also need the reviewer's note, including when a filter matches no rows.
        planner_note = next(c for c in layout.columns if c.field == 'reason')
        layout.columns.append(Column(planner_note.index + 1, 'review_note', '复审备注',
                                     planner_note.header_style, planner_note.row_style, 36, False))
    return layout


@lru_cache(maxsize=6)
def standard_notes(kind, indicators=False):
    layout = standard_layout(kind, indicators)
    with ZipFile(V4_1217_ASSET if indicators else WORKBOOK_TEMPLATES[kind][0]) as bundle:
        names = [p for p in bundle.namelist() if p.startswith('xl/comments/comment') and p.endswith('.xml')]
        if not names: return {}
        root = ET.fromstring(bundle.read(names[0]))
        by_coord = {c.get('ref'):''.join(c.itertext()) for c in root.iter(NS+'comment')}
    return {c.field:by_coord[get_column_letter(c.index)+'1'] for c in layout.columns if get_column_letter(c.index)+'1' in by_coord}


def select_layout(payload, files, v3, v2, november_30=False):
    ref = payload.get('layout') or {}
    default_kind = 'v4' if (payload.get('rule_package') or {}).get('model')=='V4' else 'v3_1130' if november_30 else 'v3' if v3 else 'v2' if v2 else 'plan'
    kind = ref.get('format') or default_kind
    if default_kind=='v4' and kind!='v4':
        return standard_layout('v4'),'v4','使用 V4 审核模板，按计划绑定的标准版本计算',False
    if november_30 and kind in ('v2','v3','legacy'):
        return standard_layout(default_kind),default_kind,'已切换审核标准，使用本版未清口径模板',False
    fallback = ref.get('fallback') or '手工计划或历史来源无可用版式，使用平台模板'
    file_id = ref.get('file_id','')
    if files and re.fullmatch(r'[0-9a-f]{32}\.xlsx',file_id):
        path = files / file_id
        try:
            from .file_store import read
            blob = read(path, 32*1024*1024)
            if hashlib.sha256(blob).hexdigest() == ref.get('sha256'):
                return read_layout(blob,kind,ref['sheet'],ref.get('mapping')),kind,'本版本导入工作表',True
        except (OSError,KeyError,ValueError,StopIteration,TypeError,BadZipFile,ET.ParseError):
            pass
        fallback = '原工作表缺失或版式无法匹配，使用平台模板'
    if kind == 'legacy': kind = 'v2'
    return standard_layout(kind),kind,fallback,False


def row_style(sheet, style, palette=()):
    if palette:
        # Preserve the source's number format, alignment and borders, even on a reordered sheet.
        style = style or palette
        font = copy(style[0])
        font.color = palette[0].color
        style = (font, palette[1], *style[2:])
    if not style: return None
    sample = Cell(sheet)
    sample.font, sample.fill, sample.border, sample.alignment, sample.number_format = style
    return sample._style


def style_target_columns(sheet, columns, template, row_count):
    """Rates and targets can be keyed in for one material and calculated for another."""
    palette = template['future_qty']
    for j, col in enumerate(columns, 1):
        if col.field not in ('replacement_rate', 'replacement_target', 'sales_target'):
            continue
        blue = row_style(sheet, col.row_style, palette.row_style)
        # Reimport takes its source style from the first row. Do not copy a
        # previous export's formula fill to rows that now require source data.
        inherited = col.row_style and col.row_style[1].fgColor == palette.row_style[1].fgColor
        if inherited:
            plain = row_style(sheet, (col.row_style[0], PatternFill(), *col.row_style[2:]))
        all_formulas = True
        for index in range(2, row_count + 2):
            cell = sheet.cell(index, j)
            if cell.data_type == 'f':
                cell._style = blue
            else:
                all_formulas = False
                if inherited:
                    cell._style = plain
        if all_formulas:
            sheet.cell(1, j)._style = row_style(sheet, col.header_style, palette.header_style)
        elif col.header_style and col.header_style[1].fgColor == palette.header_style[1].fgColor:
            sheet.cell(1, j)._style = row_style(sheet, col.header_style, template[col.field].header_style)


INDICATORS = {'sales_trend': 'avg_sales_6m', 'air_allowed': 'air_plan_qty'}


def with_indicators(columns, enabled):
    # Old uploads lack both columns. Keep the source order while inserting
    # calculated columns next to their inputs, identically in the UI and Excel.
    result = [c for c in columns if c.field not in INDICATORS]
    if enabled:
        template = {c.field:c for c in standard_layout('v4', True).columns}
        for name, anchor in INDICATORS.items():
            pos = next((i+1 for i,c in enumerate(result) if c.field == anchor), len(result))
            result.insert(pos, template[name])
    return result


def with_adjustments(columns):
    # Old V4 uploads contain only AO. Replace that group in place even on re-export.
    fields = ('adjusted_plan', 'adjusted_air')
    template = {c.field: c for c in standard_layout('v4').columns}
    anchor = next((i for i,c in enumerate(columns) if c.field in fields), len(columns))
    remaining = [c for c in columns if c.field not in fields]
    remaining[anchor:anchor] = [template[k] for k in fields]
    return remaining


def add_business_sheet(wb, payload, files, columns, ws, calc, caches, v3, v2, literal, outcome_columns, november_30=False):
    layout,kind,description,original = select_layout(payload,files,v3,v2,november_30)
    main = wb.create_sheet(layout.title,0)
    wb.active=0
    if layout.theme: wb.loaded_theme=layout.theme
    if layout.indexed_colors: wb._colors=layout.indexed_colors
    main.sheet_view.showGridLines=layout.gridlines
    main.freeze_panes=layout.freeze
    if layout.default_width: main.sheet_format.defaultColWidth=layout.default_width
    if layout.default_height: main.sheet_format.defaultRowHeight=layout.default_height
    if layout.header_height: main.row_dimensions[1].height=layout.header_height
    labels = ()
    if not original:
        labels = {tuple(r['input'].get('month_labels') or ()) for r in payload['items']} - {()}
        period = payload.get('metadata',{}).get('计划周期')
        if len(labels)==1:
            labels = tuple(next(iter(labels)))
        elif not labels and period and period_info(period,strict=False)['start']:
            labels = tuple(m+' 销量' for m in previous_sales_months(period))
        else:
            labels = ()
    indicators = kind == 'v4' and has_indicators(payload.get('rule_package') or {})
    notes = standard_notes(kind if kind in WORKBOOK_TEMPLATES else 'v2', indicators)
    display_columns=list(layout.columns)
    if kind in ('v2','v3','v3_1130','v4'):
        # Some accepted inputs contain only reference data. Present their columns first
        # and add the missing computed/review columns using the official template.
        visible={c.field for c in display_columns}
        computed={'future_qty','on_hand_months','future_days','delay_replenishment','turnover_warning','lower','upper',
                  'maintenance','small','quantity_status','advice','decision','adjusted_plan','adjusted_decision','review_note'}
        if kind == 'v4':
            computed.add('reason')
        display_columns.extend(c for c in standard_layout(kind).columns if c.field in computed-visible)
    returned = any((row.get("quantity_revision") or {}).get("history") for row in payload["items"])
    if kind == 'v4':
        display_columns = with_adjustments(with_indicators(display_columns, indicators))
    if kind == 'plan':
        visible={c.field for c in display_columns}
        display_columns.extend(c for c in standard_layout('plan').columns
                               if c.field in {'air_plan_qty','sea_plan_qty'}-visible)
        style_source=display_columns[-1]
        for key,title,width in [('advice','审批建议',36),('decision','复审决定',16),('review_note','复审备注',32)]:
            display_columns.append(Column(len(display_columns)+1,key,title,style_source.header_style,(),width,False))
    if returned and kind != 'v4':
        # Keep the older decision and note columns at their original offsets.
        template = {c.field:c for c in standard_layout('v4').columns}
        adjusted = ('adjusted_plan', 'adjusted_air')
        display_columns = [template[c.field] if c.field in adjusted else c for c in display_columns]
        visible = {c.field for c in display_columns}
        display_columns.extend(template[k] for k in adjusted if k not in visible)
    style_source=display_columns[-1]
    for key,title in outcome_columns:
        width=26 if key=='plan_outcome' or key.startswith('historical_') else 20
        display_columns.append(Column(len(display_columns)+1,key,title,style_source.header_style,(),width,False))
    # Keep all imported cells and versioned formulas at their original positions.
    if any(row.get('return_feedback') for row in payload['items']):
        display_columns.append(Column(len(display_columns)+1, 'feedback_history', '历史退回意见（含来源）',
                                      style_source.header_style, (), 52, False))
    display_columns.append(Column(len(display_columns)+1, 'material_tags', '特殊物料标签',
                                  style_source.header_style, (), 36, False))
    outcomes={key for key,_ in outcome_columns}
    # Take the calculated fields and their colors from the official workbook.
    # An upload can be unstyled or have formulas in a manual input column.
    standard = {c.field: c for c in standard_layout('v4', indicators).columns} if kind == 'v4' else {}
    calculated = {key: c for key, c in standard.items() if c.formula}
    styles = []
    for j,col in enumerate(display_columns,1):
        key=col.field
        title=col.header
        if not original and key.startswith('month') and len(labels)==6:
            title = labels[int(key[5:])]
        cell = main.cell(1,j)
        if isinstance(title,(date,datetime)): cell.value=title
        else: literal(cell,title)
        auto = calculated.get(key)
        cell._style=row_style(main,col.header_style,auto.header_style if auto else ())
        if (returned or kind == 'v4') and key in ('adjusted_plan','adjusted_air'):
            cell.comment = Comment('退回后填写该运输方式的新数量。留空保留上次有效量，填 0 取消，填原计划量恢复。\nAfter return: enter a replacement, 0 to cancel or the original to reset. Blank keeps the last saved amount.', '计划审核')
        elif kind != 'v4' and key == 'adjusted_plan':
            cell.comment = Comment('调整后的海运数量。计划员重新导入时，选择“采用全部调整量”或逐行勾选后，才会更新正式海运计划。\nRevised sea quantity. Choose the revisions to apply when reimporting the plan.', '计划审核')
        elif kind == 'v4' and key == 'review_note':
            cell.comment = Comment('本行尚未复审时可参考历史退回意见，来源另列。已有新决定时仅显示对应意见。修改此列不会更新复审记录。\n'
                                   'Prior feedback is shown only while pending. Edits are ignored on import.', '计划审核')
        elif key == 'material_tags':
            cell.comment = Comment('本版物料名称下的特殊标签，多个标签用顿号分隔。可用文本筛选中的“包含”查找单个标签。空白表示无标签。','计划审核')
        elif notes.get(key): cell.comment=Comment(notes[key],'计划审核')
        if col.width is not None or col.hidden:
            dim=main.column_dimensions[get_column_letter(j)]
            if col.width is not None: dim.width=col.width
            dim.hidden=col.hidden
        if auto:
            main.column_dimensions[get_column_letter(j)].fill = auto.row_style[1]
        styles.append(row_style(main,col.row_style,auto.row_style if auto else ()))
    main_cache={}
    ws_cache=caches['xl/worksheets/sheet1.xml']
    calc_cache=caches['xl/worksheets/sheet4.xml']
    if kind == 'v4':
        from .plan_reference_excel import add_reference_sheets
        from .v4_sources import sku
        from .v4_excel import reference_formula, air_formula
        references = add_reference_sheets(wb, payload)
        calc['AI1'], calc['AJ1'] = 'fob_usd', 'unit_cm3'
        sheet_title = main.title.replace("'", "''")
    def link(target,origin,cache,value,zero=False):
        title = origin.parent.title.replace("'", "''")
        ref = f"'{title}'!{origin.coordinate}"
        empty = '0' if zero else '""'
        target.value = f'=IF(ISBLANK({ref}),{empty},{ref})'
        cache[target.coordinate]=value
    numeric={'fleet_qty','future_fleet_qty','vehicle_parc','current_sales','shortage_qty','on_hand_qty','net_supply_before_plan',
             'open_order_net_qty','sea_plan_qty','air_plan_qty','replacement_rate','replacement_target','sales_target','avg_sales_3m','avg_sales_6m'}
    results={'future_qty','on_hand_months','future_days','delay_replenishment','turnover_warning','lower','upper','quantity_status','advice'}
    positions = {c.field: get_column_letter(j) for j,c in enumerate(display_columns,1)}
    has_adjustments = 'adjusted_plan' in positions and 'adjusted_air' in positions
    month_positions = {key:col for key,col in positions.items() if key.startswith('month')}
    future_refs = {columns[k]:positions[k] for k in ('on_hand_qty','net_supply_before_plan','sea_plan_qty','air_plan_qty') if k in positions}
    for index,row in enumerate(payload['items'],2):
        inp=effective_input(row)
        revision = row.get("quantity_revision")
        if revision:
            from .plans.quantities import planner_values
            trial_sea, trial_air = planner_values(row)
        elif kind=='v4':
            from .v4 import recorded_adjustments
            trial_sea, trial_air = recorded_adjustments(row)
        else:
            trial_sea = trial_air = None
        if kind == 'v4':
            code_ref = f"${positions['material_code']}{index}"
            ref_values = references[sku(inp['material_code'])]
            for side, letter in enumerate(('AI', 'AJ')):
                coord = f'{letter}{index}'
                calc[coord] = reference_formula(f"'{sheet_title}'!{code_ref}", side == 0)
                calc_cache[coord] = amount(ref_values[side])
        if layout.row_height: main.row_dimensions[index].height=layout.row_height
        for j,(col,style) in enumerate(zip(display_columns,styles),1):
            key=col.field
            cell=main.cell(index,j)
            cell._style=style
            audit=ws[f'{columns[key]}{index}'] if key in columns else None
            if key == 'sales_trend':
                from .v4_excel import trend_formula
                ratio = payload['rule_package']['params'][TREND_RATIO]
                cell.value = trend_formula(positions['avg_sales_3m']+str(index), positions['avg_sales_6m']+str(index), ratio)
                main_cache[cell.coordinate] = row['result'].get(key)
            elif key == 'air_allowed':
                cell.value = air_formula(code_ref, inp['material_code'], row['result'].get(key, '无数据'))
                main_cache[cell.coordinate] = row['result'].get(key, '无数据')
            elif revision and key in ('sea_plan_qty', 'air_plan_qty') and has_adjustments:
                side = 0 if key == 'sea_plan_qty' else 1
                literal(cell, revision['original'][side], True)
                if audit is not None:
                    # Recalculation in Excel must use exactly the same numbers as
                    # the cached assessment, even when only one mode was changed.
                    sheet = main.title.replace("'", "''")
                    adjust = positions[('adjusted_plan', 'adjusted_air')[side]]
                    ref = f"'{sheet}'!{adjust}{index}"
                    saved = amount(inp.get(key))
                    base = str(saved) if revision["history"] and saved is not None else f"'{sheet}'!{cell.coordinate}"
                    audit.value = f'=IF({ref}="",{base},{ref})'
                    ws_cache[audit.coordinate] = saved
            elif (kind=='v4' or returned) and key in ('adjusted_plan','adjusted_air'):
                literal(cell, trial_sea if key=='adjusted_plan' else trial_air, True)
            elif kind=='v4' and key=='adjusted_decision':
                if row['result'].get('basis_pending'):
                    continue
                from .v4_excel import adjusted_formula
                refs={k:v+str(index) for k,v in positions.items()}
                if revision and revision["history"]:
                    # A blank cell on reimport keeps the last saved amount for that mode.
                    for field in ('sea_plan_qty', 'air_plan_qty'):
                        fallback = amount(inp.get(field))
                        if fallback is not None:
                            refs[field] = str(fallback)
                params=payload['rule_package']['params']
                cell.value=adjusted_formula(refs,params['turnover_low_months'],params['turnover_high_months'])
                from .v4 import adjusted_advice
                main_cache[cell.coordinate]=adjusted_advice(inp,row['result'],trial_sea,params,trial_air)
            elif kind=='v4' and key in ('future_days','on_hand_months') and not row['result'].get('basis_pending'):
                avg=f'MAX({positions["avg_sales_3m"]}{index},{positions["avg_sales_6m"]}{index})'
                qty=positions['future_qty' if key=='future_days' else 'on_hand_qty']+str(index)
                multiplier='*30' if key=='future_days' else ''
                cell.value=f'=IF({avg}=0,"无销量",{qty}/{avg}{multiplier})'
                main_cache[cell.coordinate]=ws_cache.get(audit.coordinate) if row['result'].get(key) is not None else '无销量'
            elif key.startswith('month'):
                pos=int(key[5:])
                monthly=inp.get('monthly_sales') or {}
                month_keys=inp.get('month_labels') or list(monthly)
                raw=monthly.get(month_keys[pos]) if len(month_keys)==6 else None
                literal(cell,raw,True)
                if v3 and len(month_keys)==6:
                    link(calc.cell(index,14+pos),cell,calc_cache,cell.value)
            elif key in ('avg_sales_3m','avg_sales_6m') and kind == 'v2' and not v3 and len(month_positions)==6 and len(inp.get('month_labels') or ())==6:
                start = 3 if key=='avg_sales_3m' else 0
                area = f"{month_positions['month'+str(start)]}{index}:{month_positions['month5']}{index}"
                cell.value = f'=IF(COUNT({area})+COUNTBLANK({area})<>COLUMNS({area}),"月销量无效，请核对六个月明细",IF(COUNT({area}),AVERAGE({area}),""))'
                main_cache[cell.coordinate]=audit.value
                link(audit,cell,ws_cache,audit.value)
            elif key in ('small','maintenance'):
                if row['result'].get('basis_pending'): continue
                origin=calc.cell(index,2 if key=='small' else 5)
                ref=f"'计算依据'!{origin.coordinate}"
                cell.value=f'=IF({ref}=1,"是","否")'
                hit=calc_cache.get(origin.coordinate,origin.value)
                main_cache[cell.coordinate]='是' if hit==1 else '否'
            elif key=='quantity_status' and audit is not None:
                mode=ws[f'{columns["review_mode"]}{index}']
                status_ref=f"'计划审核结果'!{audit.coordinate}"
                mode_ref=f"'计划审核结果'!{mode.coordinate}"
                lookup={'合理':'是','偏少':'否','偏多':'否','无法计算':'数据异常','待核实':'待核实'}
                modes={'免数量审核':'免审核','人工判断':'人工审核'}
                status=ws_cache.get(audit.coordinate,audit.value)
                mode_value=ws_cache.get(mode.coordinate,mode.value)
                label=lookup.get(status) or modes.get(mode_value) or '待补资料'
                if row['result'].get('basis_pending'): literal(cell,'待补资料')
                else:
                    cell.value=(f'=IF({status_ref}="合理","是",IF(OR({status_ref}="偏少",{status_ref}="偏多"),"否",'
                                f'IF({status_ref}="无法计算","数据异常",IF({mode_ref}="免数量审核","免审核","人工审核"))))')
                    if november_30:
                        cell.value=f'=IF({status_ref}="待核实","待核实",{cell.value[1:]})'
                    main_cache[cell.coordinate]=label
            elif key=='future_qty' and revision and has_adjustments and audit is not None and audit.data_type=='f':
                link(cell, audit, main_cache, ws_cache.get(audit.coordinate))
            elif key=='future_qty' and november_30 and audit is not None and audit.data_type=='f' and all(
                    field in positions for field in ('on_hand_qty','open_order_net_qty','sea_plan_qty','air_plan_qty')):
                refs=[positions[k]+str(index) for k in ('on_hand_qty','open_order_net_qty','sea_plan_qty','air_plan_qty')]
                if inp.get('source_schema') in OPEN_SCHEMAS:
                    cell.value='='+'+'.join(refs)
                else:
                    cell.value=f'=IF(ISNUMBER({refs[1]}),{"+".join(refs)},"")'
                main_cache[cell.coordinate]=ws_cache.get(audit.coordinate)
            elif key=='future_qty' and audit is not None and audit.data_type=='f' and len(future_refs)==4:
                # Same versioned formula as the calculation sheet, using the visible input columns.
                expr=re.sub(r'(?<![A-Z])([A-Z]+)(?=[0-9])',lambda m:future_refs[m[1]],audit.value[1:])
                sea,air=(positions[field]+str(index) for field in ('sea_plan_qty','air_plan_qty'))
                cell.value=f"=IF(OR(ISBLANK({sea}),ISBLANK({air})),'计划审核结果'!{audit.coordinate},{expr})"
                main_cache[cell.coordinate]=ws_cache[audit.coordinate]
            elif key=='advice' and audit is None:
                link(cell,ws[f'{columns["quantity_status"]}{index}'],main_cache,ws_cache.get(f'{columns["quantity_status"]}{index}'))
            elif key == 'material_tags':
                literal(cell, audit.value)
            elif key in outcomes:
                # Frozen version dispositions must not change when someone edits a requested quantity in Excel.
                literal(cell,audit.value,key!='plan_outcome')
            elif key=='feedback_history':
                history = row.get('return_feedback')
                if history:
                    literal(cell, history_label(history) + ' · ' + feedback_note(history))
            elif key=='review_note':
                value = review_note(row)
                literal(cell, value)
                if value and not row.get('decision'):
                    history = row.get('return_feedback')
                    origin = history_label(history) if history and feedback_note(history) == value else ''
                    label = '上轮退回原因' if row.get('return_reason') else '历史退回意见'
                    cell.comment = Comment(f'{label} {origin} / Previous return reason', '计划审核')
            elif audit is not None and (audit.data_type=='f' or key in results):
                link(cell,audit,main_cache,ws_cache.get(audit.coordinate,audit.value))
            elif key in ('adjusted_plan','adjusted_decision'):
                # No separate signed-off adjustment exists in the plan's recorded workflow.
                continue
            else:
                value=audit.value if audit is not None else inp.get(key)
                zero_blank=november_30 and (key in ('on_hand_qty','fleet_qty') or
                                           key=='open_order_net_qty' and inp.get('source_schema') in OPEN_SCHEMAS)
                if zero_blank: value=inp.get(key)
                literal(cell,value,key in numeric)
                if audit is not None and key not in ('decision','reason','air_reason','reason_code'):
                    zero=zero_blank or key in ('sea_plan_qty','air_plan_qty')
                    link(audit,cell,ws_cache,0 if zero and cell.value is None else cell.value,zero)
    if standard and payload['items']:
        style_target_columns(main, display_columns, standard, len(payload['items']))
    if 'quantity_status' in positions and payload['items']:
        col=positions['quantity_status']
        for label,fg,bg in [('是','006100','C6EFCE'),('否','9C0006','FFC7CE')]:
            rule=CellIsRule(operator='equal',formula=[f'"{label}"'],font=Font(color=fg),fill=PatternFill('solid',fgColor=bg))
            main.conditional_formatting.add(f'{col}2:{col}{main.max_row}',rule)
    main.auto_filter.ref=main.dimensions
    return {'xl/worksheets/sheet1.xml':main_cache,'xl/worksheets/sheet2.xml':ws_cache,'xl/worksheets/sheet5.xml':calc_cache},description
