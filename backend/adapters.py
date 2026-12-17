"""File adapters produce a stable, source-addressed input contract."""
from io import BytesIO, StringIO
from pathlib import Path
from collections import Counter
import csv
import zipfile
import time,re
from openpyxl import load_workbook
from .rules import number, serial
from .rules import canonical_reason, sales_input_errors
from .workbook_language import canonical_workbook_header
from .import_adjustments import (
    ADJUSTED_HEADERS, QUANTITY_RECEIPT_VERSION, TRIAL_HEADERS,
    adjustment_header, note_difference, read_adjusted_quantity,
)

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 10000
FIELDS = {
    "material_code": "物料号", "material_name": "物料名称", "material_type": "物料类型", "material_abc": "物料分类ABC",
    "vehicle_model": "车型", "local_abc": "本地ABC", "is_key_model": "是否重点车型", "fleet_qty": "装车量", "vehicle_parc": "备件保有量",
    "future_fleet_qty": "未来装车量", "current_sales": "当月销量", "shortage_qty": "缺货",
    "avg_sales_3m": "近三个月月均销量", "avg_sales_6m": "近六个月月均销量", "replacement_rate": "稳态更换率",
    "replacement_target": "更换率目标库存", "sales_target": "销量目标库存", "net_supply_before_plan": "审核前净额",
    "sea_plan_qty": "海运计划", "air_plan_qty": "空运计划", "on_hand_qty": "在库数量", "in_transit_qty": "在途数量",
    "on_order_qty": "在订数量", "open_order_net_qty": "未清（在途+在订-缺货）",
    "demand_deduction_qty": "需求抵扣数量", "uom": "计量单位", "quantity_step": "订货步长",
    "reason_code": "原因类别", "reason": "计划说明", "air_reason": "空运说明", "source_line_id": "源明细行ID", "source_note": "备注",
}
ENGLISH_FIELDS = {
    'material_code': 'Material number',
    'material_name': 'Material name',
    'material_type': 'Material type',
    'material_abc': 'Material ABC class',
    'vehicle_model': 'Vehicle model',
    'local_abc': 'Local ABC',
    'is_key_model': 'Priority model',
    'fleet_qty': 'Installed base',
    'vehicle_parc': 'Vehicle parc for this part',
    'future_fleet_qty': 'Projected installed base',
    'current_sales': 'Current-month sales',
    'shortage_qty': 'Shortage quantity',
    'avg_sales_3m': 'Average monthly sales (3 months)',
    'avg_sales_6m': 'Average monthly sales (6 months)',
    'replacement_rate': 'Steady-state replacement rate',
    'replacement_target': 'Replacement-based stock target',
    'sales_target': 'Sales-based stock target',
    'net_supply_before_plan': 'Pre-review net supply',
    'sea_plan_qty': 'Sea freight plan',
    'air_plan_qty': 'Air freight plan',
    'on_hand_qty': 'On-hand quantity',
    'in_transit_qty': 'In-transit quantity',
    'on_order_qty': 'On-order quantity',
    'open_order_net_qty': 'Net outstanding quantity',
    'demand_deduction_qty': 'Demand deduction',
    'uom': 'Unit of measure',
    'quantity_step': 'Order increment',
    'reason_code': 'Reason category',
    'reason': 'Plan notes',
    'air_reason': 'Air freight notes',
    'source_line_id': 'Source line ID',
    'source_note': 'Notes',
}

PLAN_COLUMNS = ("material_code", "material_name", "sea_plan_qty", "air_plan_qty", "reason_code", "reason", "air_reason")
PLAN_QUANTITIES = ("sea_plan_qty", "air_plan_qty")
PLAN_LABELS = {FIELDS[key] for key in PLAN_COLUMNS}
REFERENCE_HEADERS = {"large_value_flag": "高单价大体积识别", "current_sales": "当月销量", "shortage_qty": "缺货"}


def source_columns(headers, mapping):
    columns = {}
    available = set(headers)
    for key, label in FIELDS.items():
        candidates = (mapping[key], key) if mapping.get(key) else (label, ENGLISH_FIELDS[key], key)
        match = next((title for title in candidates if title in available), None)
        if match is not None:
            columns[key] = match
    return columns


def plan_header(label):
    """An annotated plan header keeps the field name on its first line."""
    label = canonical_workbook_header(label)
    if isinstance(label, str):
        lines = label.splitlines()
        if len(lines) > 1 and (lines[0].strip() in PLAN_LABELS or lines[0].strip() in ADJUSTED_HEADERS):
            return lines[0].strip()
    return label


LEGACY_MAP = {"A": "material_code", "B": "material_name", "C": "material_type", "D": "local_abc", "E": "material_abc",
              "F": "is_key_model", "G": "fleet_qty", "I": "avg_sales_6m", "J": "avg_sales_3m", "S": "on_hand_qty",
              "T": "net_supply_before_plan", "U": "sea_plan_qty", "V": "air_plan_qty", "W": "replacement_rate",
              "X": "replacement_target", "Y": "sales_target"}
V2_HEADERS = {
    **{key: FIELDS[key] for key in ("material_code", "material_name", "material_type", "vehicle_model", "local_abc",
                                    "material_abc", "fleet_qty", "vehicle_parc", "sea_plan_qty", "air_plan_qty")},
    "is_key_model": "是否是重点车型", "avg_sales_3m": "近三个月月均销量", "avg_sales_6m": "近半年月均销量",
    "on_hand_qty": "库存", "net_supply_before_plan": "库存+在途+在定-需求", "replacement_rate": "更换率",
    "replacement_target": "目标库存-稳态更换率", "sales_target": "目标库存-销量",
}
V3_1130_HEADERS = {key: title for key, title in V2_HEADERS.items() if key != 'net_supply_before_plan'}
V3_1130_HEADERS.update(open_order_net_qty=FIELDS['open_order_net_qty'],
                       replacement_target='目标库存---稳态更换率', sales_target='目标库存---销量')

def v2_sales(months):
    values = []
    for raw in months:
        if raw is None or raw == "":
            continue
        try:
            value = number(raw)
            if value is None or value < 0:
                raise ValueError()
        except ValueError:
            return "月销量无效，请核对六个月明细"
        values.append(value)
    return serial(sum(values) / len(values)) if values else None

def canonical(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    return str(value).strip()

def boolean(value):
    if value is True or str(value).strip().casefold() in ("true", "是", "1", "yes", "y"):
        return True
    if value is False or str(value).strip().casefold() in ("false", "否", "0", "no", "n"):
        return False
    return None

def normalize(item, row, sheet, filename, net_mode="NET_PROVIDED", legacy=False):
    item = {k: v if isinstance(v,(dict,list)) else canonical(v) for k, v in item.items()}
    item["material_code"] = str(item.get("material_code") or "").strip()
    item["is_key_model"] = boolean(item.get("is_key_model"))
    item["uom"] = item.get("uom") or "PCS"
    item["quantity_step"] = item.get("quantity_step") or "1"
    for key in PLAN_QUANTITIES:
        item[key] = item.get(key) if item.get(key) not in (None, "") else "0"
    item["source"] = {"file": Path(filename).name, "sheet": sheet, "row": row, "adapter": "UK0804-v1" if legacy else "STANDARD-v1"}
    item["source_values"] = dict(item)
    item["source_values"].pop("source_values", None)
    if "reason_code" in item:
        item["reason_code"] = canonical_reason(item["reason_code"])
    if net_mode == "COMPONENTS":
        keys = ("on_hand_qty", "in_transit_qty", "on_order_qty", "demand_deduction_qty")
        try:
            vals = [number(item.get(key)) for key in keys]
            if any(v is None for v in vals):
                item["net_supply_before_plan"] = None
            else:
                item["net_supply_before_plan"] = serial(vals[0]+vals[1]+vals[2]-vals[3])
        except ValueError:
            item["net_supply_before_plan"] = "分项数量无效"
    return item

def parse_file(data, filename, kind="standard", mapping=None, net_mode="NET_PROVIDED", sheet_name=None, *, reference_lookup=None):
    started=time.monotonic()
    plan_upload = kind == "plan"
    limit = 32*1024*1024 if kind in ('v3','plan','standard') and Path(filename).suffix.lower()=='.xlsx' else MAX_BYTES
    if len(data) > limit:
        raise ValueError(f"文件超过{limit//1024//1024}MiB，请分批处理")
    suffix = Path(filename).suffix.lower()
    mapping = mapping or {}
    labels = {key:plan_header(value) for key,value in mapping.items()} if kind == "plan" else mapping
    if kind in ("legacy", "v2", "v3") and net_mode != "NET_PROVIDED":
        raise ValueError("审核原表须使用已提供净额")
    if net_mode not in ("NET_PROVIDED", "COMPONENTS"):
        raise ValueError("请选择明确的净供给口径")
    items, headers, issues = [], [], []
    adjusted_quantities = []
    indices = {}
    review_1130 = review_v4 = False
    schema = None

    def add_item(item, row, sheet, formulas=None, percent=()):
        if plan_upload:
            for field in (*PLAN_QUANTITIES, *TRIAL_HEADERS):
                raw = item.get(field)
                info = (formulas or {}).get(field, {})
                if raw in (None, ''):
                    continue
                message = None
                if field in percent or '%' in str(raw) or '％' in str(raw):
                    message = '计划量不能使用百分比，请改为数量格式并核对数值'
                elif info and (info.get('cached') is None or str(raw).startswith('外部引用公式')):
                    message = str(raw)
                elif field not in TRIAL_HEADERS:
                    try:
                        value = number(raw)
                        if value is not None and value < 0:
                            message = '计划量不能为负数'
                    except ValueError:
                        pass  # Other field errors remain visible in the draft for correction.
                if message:
                    issues.append({'row':row, 'material_code':str(item.get('material_code') or ''), 'field':field,
                                   'raw_value':str(info.get('formula', raw))[:160], 'message':message,
                                   'repair_hint':'请核对原值，填非负数量，公式先重算并保存'})
                    if field in TRIAL_HEADERS:
                        item.pop(field, None)
        revisions = {field: item.pop(field, None) for field in TRIAL_HEADERS}
        normalized = normalize(item, row, sheet, filename, net_mode, kind == "legacy")
        if kind in ("v2", "v3"):
            normalized["source"]["adapter"] = "PLAN-" + (schema or kind.upper())
        for field, raw_adjustment in revisions.items():
            if not normalized['material_code'] or canonical(raw_adjustment) in (None, ''):
                continue
            mode, label = ('sea', '海运') if field == 'trial_sea_qty' else ('air', '空运')
            try:
                adjusted = read_adjusted_quantity(raw_adjustment)
                if review_v4:
                    normalized[field] = adjusted
                normalized['source_values'][field] = adjusted
                if plan_upload:
                    note_difference(adjusted_quantities, row, normalized['material_code'],
                                    canonical(item.get(mode+'_plan_qty')), adjusted, blank_means_zero=kind != 'plan', mode=mode)
            except ValueError:
                issues.append({'row': row, 'material_code': normalized['material_code'], 'field': field,
                               'raw_value': str((formulas or {}).get(field,{}).get('formula',raw_adjustment))[:160],
                               'message': f'调整后{label}量须为非负数', 'repair_hint': f'在「{TRIAL_HEADERS[field][0]}」填写非负数量或留空，公式请重新计算后保存'})
        if kind == "v3" and normalized["material_code"]:
            for error in sales_input_errors(normalized):
                issues.append({"row": row, "material_code": normalized["material_code"],
                               **error, "repair_hint": "补齐本期实际数量后重新上传"})
        if formulas:
            normalized["source_formulas"] = formulas
        if plan_upload:
            # Keep supplied zeros distinct from an empty cell, including a formula with no cached value.
            supplied = {key: canonical((formulas or {}).get(key, {}).get("cached", item.get(key)))
                        for key in PLAN_QUANTITIES}
            normalized["source_values"].update(supplied)
            has_revision = any(normalized["source_values"].get(k) not in (None, "") for k in TRIAL_HEADERS)
            # A revision-only sheet may leave both cells blank to keep that row.
            # The version-aware import still requires a declaration for any new SKU.
            revision_only = not any(k in indices for k in PLAN_QUANTITIES) and any(k in indices for k in TRIAL_HEADERS)
            if (normalized["material_code"] and not has_revision and not revision_only
                    and all(value in (None, "") for value in supplied.values())):
                issues.append({"row": row, "material_code": normalized["material_code"], "field": "plan_quantities",
                               "message": "海运计划和空运计划至少填写一项", "repair_hint": "填写本期计划数量，明确不补货可填 0"})
        items.append(normalized)

    if suffix == ".xlsx":
        try:
            with zipfile.ZipFile(BytesIO(data)) as archive:
                infos = archive.infolist()
                if sum(i.file_size for i in infos) > 250*1024*1024 or len(infos) > 5000:
                    raise ValueError("工作簿解压后过大")
                if any("vbaproject" in i.filename.lower() or "externallinks/" in i.filename.lower() for i in infos):
                    raise ValueError("不接受宏或外部链接工作簿")
            wb = load_workbook(BytesIO(data), read_only=True, data_only=True)
            formula_book=load_workbook(BytesIO(data),read_only=True,data_only=False)
            if len(wb.sheetnames) > 20:
                raise ValueError("工作表数量超过20")
            if kind == "legacy" and "Sheet1" not in wb.sheetnames:
                raise ValueError("未找到英国0804的Sheet1")
            default_sheet = "Sheet1" if kind == "legacy" else "审核表" if kind in ("v2", "v3") else wb.sheetnames[0]
            if kind == "plan" and not mapping and not sheet_name and "计划明细" in wb.sheetnames:
                candidate = next(wb["计划明细"].values, ())
                if FIELDS["material_code"] in map(plan_header, candidate):
                    default_sheet = "计划明细"
            if kind in ("standard", "plan") and not mapping and not sheet_name and "审核表" in wb.sheetnames:
                candidate = [canonical_workbook_header(h) for h in next(wb["审核表"].values, ())]
                if (all(h in candidate for h in V2_HEADERS.values()) or FIELDS['open_order_net_qty'] in candidate
                        or (plan_upload and "近半年月均销量" in candidate)):
                    default_sheet = "审核表"
            if plan_upload and not mapping and not sheet_name and default_sheet != "审核表" and "Sheet1" in wb.sheetnames:
                candidate = next(wb["Sheet1"].values, ())
                if len(candidate) >= 32 and candidate[19:21] == ("库存+在途-需求", "海运计划"):
                    default_sheet = "Sheet1"
                    kind = "legacy"
            ws = wb[sheet_name or default_sheet]
            if (ws.max_row or 0) > MAX_ROWS+1 or (ws.max_column or 0) > 100:
                raise ValueError("超过10000行或100列限制")
            rows = ws.iter_rows(values_only=True)
            formula_rows=formula_book[ws.title].iter_rows()
            next(formula_rows)
            headers = [canonical_workbook_header(str(x or "").strip()) for x in next(rows)]
            if kind == "plan":
                headers = [plan_header(header) for header in headers]
            if len(headers)>100:raise ValueError("超过100列限制")
            if kind!='legacy' and len([h for h in headers if h])!=len(set(h for h in headers if h)):raise ValueError('表头存在重名列，请先区分字段')
            if kind == "legacy" and (len(headers) < 32 or headers[19] != "库存+在途-需求" or headers[20] != "海运计划"):
                raise ValueError("与英国0804模板不符，请使用标准表映射")
            from openpyxl.utils import column_index_from_string
            # A standard-data export can also contain these two fields. Its own
            # complete key set must not be mistaken for a review workbook.
            plain_standard = kind == 'standard' and all(label in headers for label in FIELDS.values())
            review_1130 = not plain_standard and '未来装车量' in headers and FIELDS['open_order_net_qty'] in headers
            review_v4 = review_1130 and ('首次审批是否同意' in headers or ('计划备注' in headers and '价格' in wb.sheetnames and '体积' in wb.sheetnames))
            if review_v4:
                schema = 'V4-1217' if '销量趋势' in headers or '是否可以空运' in headers else 'V4-1211'
            elif review_1130:
                schema = 'V3-1130'
            if kind in ("standard", "plan") and (review_1130 or (
                    not mapping and (all(h in headers for h in V2_HEADERS.values()) or
                                     (ws.title == "审核表" and "近半年月均销量" in headers)))):
                kind = "v3" if "未来装车量" in headers else "v2"
            original_review = kind in ("v2", "v3")
            if original_review:
                if net_mode != "NET_PROVIDED":
                    raise ValueError("审核原表须使用已提供净额")
                review_headers = V3_1130_HEADERS if review_1130 else V2_HEADERS
                missing = [h for h in [*review_headers.values(), "当月销量"] if h not in headers]
                if missing:
                    raise ValueError("审核原表缺少列：" + "、".join(missing))
                indices = {key:headers.index(header) for key,header in review_headers.items()}
                if "未来装车量" in headers:
                    indices["future_fleet_qty"] = headers.index("未来装车量")
                    kind = "v3"
                    if "缺货" not in headers:
                        raise ValueError("V3 审核表缺少必填列：U 缺货")
                elif kind == "v3":
                    raise ValueError("V3 审核表缺少列：未来装车量")
                indices.update({key:headers.index(label) for key,label in REFERENCE_HEADERS.items() if label in headers})
                if review_v4:
                    indices.pop('large_value_flag',None)
                    if '计划备注' in headers:
                        indices['reason']=headers.index('计划备注')
                if not plan_upload and kind != "v3" and "备注" in headers:
                    indices["source_note"] = headers.index("备注")
                month_end = headers.index("当月销量")
                month_start = indices["avg_sales_6m"] + 1
                # V4-1217 puts a trend indicator before the six monthly values.
                if review_v4 and headers[month_start:month_start + 1] == ["销量趋势"]:
                    month_start += 1
                if month_end - month_start != 6:
                    raise ValueError("近半年月均销量与当月销量之间须有六列月销量，并按从早到晚排列")
                month_labels = headers[month_end-6:month_end]
                if not all(month_labels) or len(set(month_labels)) != 6:
                    raise ValueError("六个月的月销量列须分别标明月份")
            elif kind == "legacy":
                indices = {key:column_index_from_string(col)-1 for col,key in LEGACY_MAP.items()}
                indices.update({key:headers.index(label) for key,label in REFERENCE_HEADERS.items() if label in headers})
                month_labels = headers[10:16]
            else:
                indices = {key:headers.index(label) for key,label in source_columns(headers, labels).items()}
            if plan_upload or review_v4:
                for key, titles in TRIAL_HEADERS.items():
                    header = adjustment_header(headers, titles)
                    if header:
                        indices[key] = headers.index(header)
            for r, row_values in enumerate(rows, 2):
                formula_cells=next(formula_rows,())
                formula_values=tuple(cell.value for cell in formula_cells)
                percent={key for key in (*PLAN_QUANTITIES,*TRIAL_HEADERS)
                         if key in indices and indices[key]<len(formula_cells) and
                         '%' in (formula_cells[indices[key]].number_format or '')} if plan_upload else ()
                if r>MAX_ROWS+1 or len(row_values)>100:raise ValueError("超过10000行或100列限制")
                if time.monotonic()-started>30:raise ValueError("文件解析超过30秒，请缩小工作簿后重试")
                if not any(v is not None and str(v).strip() for v in row_values):
                    continue
                item = {key:row_values[index] if index < len(row_values) else None for key,index in indices.items()}
                if original_review and not any(item.get(k) not in (None, "") for k in indices if k not in ("avg_sales_3m", "avg_sales_6m")) and not any(x is not None for x in row_values[month_end-6:month_end]):
                    continue
                provenance={}
                for key,index in indices.items():
                    formula=formula_values[index] if index<len(formula_values) else None
                    formula=getattr(formula,'text',formula)
                    if isinstance(formula,str) and formula.startswith('='):
                        provenance[key]={'formula':formula,'cached':item.get(key)}
                        if item.get(key) is None:item[key]='公式没有缓存，请在Excel重新计算并保存'
                        if re.search(r'\[[^\]]+\][^!]*!',formula):item[key]='外部引用公式不接受，请提供核实后的数值'
                if original_review:
                    if review_v4:
                        item['v4_supplied_averages']=[k for k in ('avg_sales_3m','avg_sales_6m') if isinstance(row_values[indices[k]],(float,int)) and k not in provenance]
                    if review_1130:
                        item["source_schema"] = schema
                        if '未来库存' in headers:
                            pos = headers.index('未来库存')
                            formula = formula_values[pos] if pos < len(formula_values) else None
                            if isinstance(formula, str) and formula.startswith('='):
                                provenance['future_qty'] = {'formula': formula, 'cached': row_values[pos]}
                    months = list(row_values[month_end-6:month_end])
                    for pos, raw in enumerate(formula_values[month_end-6:month_end]):
                        if months[pos] is None and str(getattr(raw, "text", raw)).startswith("="):
                            months[pos] = "月销量公式缺少缓存"
                    for key, series in (('avg_sales_3m',months[-3:]),('avg_sales_6m',months)):
                        computed=v2_sales(series)
                        # V4 reads L/M as stored. Author-entered Excel decimals can change a strict 3/9-month comparison.
                        if not (review_v4 and computed!='月销量无效，请核对六个月明细' and
                                isinstance(row_values[indices[key]],(int,float)) and key not in provenance):
                            item[key]=computed
                    item["monthly_sales"] = dict(zip(month_labels, map(canonical, months)))
                    item["month_labels"] = month_labels
                    item["is_key_model"] = boolean(item.get("is_key_model")) is True
                elif kind == "legacy" and len(set(month_labels)) == 6 and all(month_labels):
                    item["monthly_sales"] = dict(zip(month_labels, map(canonical,row_values[10:16])))
                    item["month_labels"] = month_labels
                add_item(item, r, ws.title, provenance, percent)
            if review_v4 and (reference_lookup is not None or '体积' in wb.sheetnames):
                from .v4_sources import read_columns, sku, workbook_air
                diagnostics={}
                wanted = {sku(i['material_code']) for i in items}
                lookup = reference_lookup
                if lookup is None and '价格' in wb.sheetnames:
                    lookup = read_columns(wb, wanted, diagnostics)
                    air = {}
                else:
                    lookup = lookup or {}
                    missing = {k for k in wanted if len(lookup.get(k, ())) < 3 or not lookup[k][2]}
                    air = workbook_air(wb, missing)
                for item in items:
                    key=sku(item['material_code'])
                    item['v4_lookup']=lookup.get(key,[None,None])
                    if air.get(key):
                        item['v4_lookup'] = [*item['v4_lookup'][:2], air[key]]
                    if reference_lookup is None:
                        item['lookup_state']='workbook' if key in lookup else 'unmatched'
                        item['lookup_checks']=sorted(diagnostics.get(key,()))
            wb.close()
            formula_book.close()
        except (zipfile.BadZipFile, KeyError, StopIteration) as e:
            raise ValueError("无法读取工作簿或指定工作表") from e
    elif suffix == ".csv" and kind not in ("legacy", "v2", "v3"):
        try:
            reader = csv.DictReader(StringIO(data.decode("utf-8-sig")))
            headers = reader.fieldnames or []
            if kind == "plan":
                headers = [plan_header(header) for header in headers]
                reader.fieldnames = headers
            if len(headers)!=len(set(headers)):raise ValueError('表头存在重名列，请先区分字段')
            if len(headers) > 100:
                raise ValueError("超过100列限制")
            columns = source_columns(headers, labels)
            indices = {key: headers.index(label) for key,label in columns.items()}
            if plan_upload or review_v4:
                for key, titles in TRIAL_HEADERS.items():
                    header = adjustment_header(headers, titles)
                    if header:
                        indices[key] = headers.index(header)
            for r, source in enumerate(reader, 2):
                if r > MAX_ROWS+1:
                    raise ValueError("超过10000行限制")
                if kind == "plan" and not any(value is not None and str(value).strip() for value in source.values()):
                    continue
                item = {k: source.get(columns.get(k)) if k in columns else None for k in FIELDS}
                for key in TRIAL_HEADERS:
                    if key in indices:
                        item[key] = source.get(headers[indices[key]])
                add_item(item, r, "CSV")
        except UnicodeDecodeError as e:
            raise ValueError("CSV需要使用UTF-8编码") from e
    else:
        raise ValueError("仅支持.xlsx和UTF-8 .csv")
    if not items:
        raise ValueError("文件中没有可读取的数据行")
    codes = Counter(i["material_code"] for i in items)
    for item in items:
        if not item["material_code"] or codes[item["material_code"]] > 1:
            issues.append({"row": item["source"]["row"], "material_code": item["material_code"], "field": "material_code",
                           "message": "物料号为空或重复，请先按物料汇总", "repair_hint": "检查物料号，并按声明的物料汇总粒度整理后重新上传"})
    by_row={i['source']['row']:i for i in items}
    issues.sort(key=lambda issue: issue["row"])
    for error in issues:
        error.update({'file':filename,'sheet':by_row[error['row']]['source']['sheet']})
    return {"items": items, "field_positions": indices, "headers": headers, "issues": issues, "file_hash": __import__('hashlib').sha256(data).hexdigest(), "net_mode": net_mode,
            "basis_code": schema.replace("-", "_") + "_OPEN" if schema else {"legacy":"UK0804_NET", "v2":"V2_NET", "v3":"V3_NET"}.get(kind, "STANDARD_"+net_mode), "mapping": mapping, "kind": kind,
            "plan_format": kind if plan_upload else None, "plan_quantities_checked": plan_upload,
            **({"quantity_receipt_version": QUANTITY_RECEIPT_VERSION, "plan_adjustments_checked": True, "adjusted_quantities": adjusted_quantities} if plan_upload else {})}

def legacy_evidence(path):
    data = Path(path).read_bytes()
    result = parse_file(data, Path(path).name, kind="legacy")
    wb = load_workbook(BytesIO(data), read_only=False, data_only=True)
    ws = wb["Sheet1"]
    for item in result["items"]:
        r = item["source"]["row"]
        item["legacy"] = {k: ws[f"{col}{r}"].value for k, col in {"lower": "AA", "upper": "AB", "future_qty": "Z", "maintenance": "AC", "small": "AD", "status": "AE", "advice": "AF"}.items()}
    wb.close()
    return result
