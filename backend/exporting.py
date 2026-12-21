"""Editable numeric formulas plus frozen audit evidence, with truthful initial caches."""
from io import BytesIO
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET
import json
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties
from .rules import number, default_package, corrected_v3, is_v3_1130, FLAG_LABELS, PARAM_LABELS, MODEL_V2, MODEL_V3, REASON_LABELS
from .material_tags import CLASS_GROUPS, material_tags
from .table_query import decision_label
from .return_feedback import note
from .governance import effective_input
from .v4 import OPEN_SCHEMAS, minimum_stock

COLS=[('material_code','物料号'),('material_name','物料名称'),('sea_plan_qty','海运计划'),('air_plan_qty','空运计划'),('net_supply_before_plan','审核前净额'),('future_qty','未来库存（公式）'),('lower','库存下限（公式）'),('upper','库存上限（公式）'),('quantity_status','系统数量结论（公式）'),('review_mode','审核方式'),('data_status','数据状态（公式）'),('manual_flags','审核时人工关注'),('suggested_sea_qty','建议海运量（公式）'),('residual_excess','剩余超储（公式）'),('reason','计划说明'),('air_reason','空运说明'),('decision','人工决定（留档）'),('reviewer_name','审核人'),('review_reason','复审依据'),('replacement_target','更换率目标库存'),('sales_target','销量目标库存'),('reason_code','计划原因类别'),('review_reason_code','复审原因类别'),('source_file','基础数据文件'),('source_row','基础数据行'),('plan_file','计划文件'),('plan_row','计划源行'),('material_abc','物料分类ABC'),('is_key_model','是否重点车型'),('fleet_qty','装车量'),('avg_sales_3m','三个月月均销量'),('avg_sales_6m','六个月月均销量'),('m','月均销量最大值（公式）'),('pipeline_days','管道库存可用周转天数（口径待确认）'),('future_days','下单后周转天数（口径待确认）'),('on_hand_qty','在库数量'),('replacement_rate','稳态更换率'),('quantity_step','订货步长'),('material_type','物料类型'),('original_status','审核时数量结论（留档）'),('original_data','审核时数据状态（留档）'),('original_lower','审核时库存下限（留档）'),('original_upper','审核时库存上限（留档）'),('original_future','审核时未来库存（留档）'),('submission_reason','带问题提交说明'),('submission_user','提交确认人'),('submission_at','提交确认时间'),('final_exception','例外终审说明'),('in_transit_qty','在途数量'),('on_order_qty','在订数量'),('uom','计量单位')]
NUMERIC={'sea_plan_qty','air_plan_qty','net_supply_before_plan','future_qty','lower','upper','suggested_sea_qty','residual_excess','replacement_target','sales_target','source_row','plan_row','fleet_qty','avg_sales_3m','avg_sales_6m','m','on_hand_qty','replacement_rate','quantity_step','original_lower','original_upper','original_future','in_transit_qty','on_order_qty'}
TEXT={'WITHIN':'合理','BELOW':'偏少','ABOVE':'偏多','NOT_APPLICABLE':'不适用','UNAVAILABLE':'无法计算','AUTO':'规则计算','MANUAL':'人工判断','EXEMPT':'免数量审核','VALID':'有效','WARNING':'需关注','ERROR':'数据错误','PENDING':'待补数据','APPROVED':'已批准','BATCH_APPROVED':'整批通过','EXCEPTION_APPROVED':'例外批准'}
TEXT['VERIFY']='待核实'

def n(v):
    try:return number(v)
    except ValueError:return None

def literal(cell,value,numeric=False):
    parsed=n(value) if numeric else None
    if parsed is not None:cell.value=float(parsed)
    elif value is None:cell.value=None
    else:cell.value=str(value);cell.data_type='s'

def _cached_value(value):
    if value is None:
        return "str", ""
    if isinstance(value, bool):
        return "b", "1" if value else "0"
    if isinstance(value, (Decimal, float, int)):
        return "n", str(value)
    return "str", str(value)


def _fill_caches(data, values):
    """Patch only empty formula results written by openpyxl in this process."""
    if not values:
        return data
    from xml.sax.saxutils import escape
    import re
    remaining = values.copy()

    def fill(match):
        coordinate = match[2].decode("ascii")
        if coordinate not in remaining:
            return match[0]
        kind, text = _cached_value(remaining.pop(coordinate))
        xml = escape(text).replace("\r", "&#13;").encode("utf-8")
        return match[1] + b' t="' + kind.encode() + b'">' + match[3] + b'<v>' + xml + b'</v></c>'

    patched = re.sub(rb'(<c r="([A-Z]+[0-9]+)"(?: s="[0-9]+")?)>(<f>[^<]*</f>)<v(?: ?/|></v)></c>',
                     fill, data)
    if not remaining:
        return patched
    # Retain the general writer for unfamiliar serialization and non-formula cells.
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    root = ET.fromstring(data)
    for cell in root.iter(ns + 'c'):
        if cell.get('r') in values:
            kind, text = _cached_value(values[cell.get('r')])
            v = cell.find(ns + 'v')
            if v is None:
                v = ET.SubElement(cell, ns + 'v')
            cell.set('t', kind)
            v.text = text
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def cached_book(wb, caches):
    from openpyxl.writer.excel import ExcelWriter
    # The first archive is immediately read back to fill result caches. Avoid
    # a full extra compression pass, while keeping the final XLSX compressed.
    raw, out = BytesIO(), BytesIO()
    with ZipFile(raw, 'w', ZIP_DEFLATED, compresslevel=1) as staging:
        ExcelWriter(wb, staging).write_data()
    wb.close()
    with ZipFile(raw) as source, ZipFile(out, 'w', ZIP_DEFLATED) as target:
        for entry in source.infolist():
            data = source.read(entry)
            if entry.filename in caches:
                data = _fill_caches(data, caches[entry.filename])
            target.writestr(entry, data)
    return out.getvalue()

V2_COLUMNS = [
    ('vehicle_model', '车型'), ('vehicle_parc', '备件保有量'), ('on_hand_months', '在库周转（月）'),
    ('delay_replenishment', '建议延迟补货'), ('advice', '审批建议'), ('source_note', '备注'),
]



def write_v3_rule_inputs(params, calc, package):
    ranges = {}
    for index, (key, label) in enumerate(CLASS_GROUPS, 5):
        column = get_column_letter(index)
        params.cell(1, index, label+'关键词')
        words = package['keywords'].get(key, [])
        if is_v3_1130(package):
            words = [word.strip() for word in words if word.strip()]
        for row, value in enumerate(words, 2):
            literal(params.cell(row, index), value)
        ranges[key] = f"'规则参数'!${column}$2:${column}${max(2, len(words)+1)}"
    params['K1'], params['L1'] = '指定物料号', '指定审核类型'
    for row, (code, kind) in enumerate(package.get('overrides', {}).items(), 2):
        literal(params.cell(row, 11), code)
        literal(params.cell(row, 12), kind)
    last = max(2, len(package.get('overrides', {}))+1)
    ranges['override_codes'] = f"'规则参数'!$K$2:$K${last}"
    ranges['override_types'] = f"'规则参数'!$L$2:$L${last}"
    headers = [*(f'前 {j} 月销量' for j in range(6, 0, -1)), '销量月份（早到晚）',
               *(label+'关键词命中' for _, label in CLASS_GROUPS), '指定审核类型', '需求抵扣数量', '更换率储备月数', '销量储备月数', '来源更换率目标', '来源销量目标', '核定稳态更换率']
    for col, label in enumerate(headers, 14):
        calc.cell(1, col, label)
    return ranges


def write_target_formulas(ws, calc, idx, row, formula):
    basis=row['result'].get('master_basis') or {}
    item=effective_input(row)
    source=row['input']
    if 'replacement_rate' in basis.get('master_fields',[]):
        rate_ref=f"'计算依据'!AF{idx}"
        literal(calc.cell(idx,32),item.get('replacement_rate'),True)
        formula(ws,f'AK{idx}',f'IF(EXACT(A{idx},\'计算依据\'!A{idx}),{rate_ref},"")',n(item.get('replacement_rate')))
    funcs={'up':'ROUNDUP','nearest':'ROUND','down':'ROUNDDOWN'}
    for key,detail in basis.get('targets',{}).items():
        replacement=key=='replacement_target'
        target='T' if replacement else 'U'
        period_col,source_col=(28,30) if replacement else (29,31)
        literal(calc.cell(idx,period_col),detail['months'],True)
        master=basis.get('source_targets',{})
        literal(calc.cell(idx,source_col),master.get(key,source.get(key)),True)
        period=f"'计算依据'!{get_column_letter(period_col)}{idx}"
        fallback=f"'计算依据'!{get_column_letter(source_col)}{idx}"
        refs=[f'AK{idx}',f'AD{idx}'] if replacement else [{'3m':'AE','6m':'AF','max':'AG'}[detail['window']]+str(idx)]
        if replacement and 'replacement_rate' not in basis['master_fields']: continue
        operands=','.join([*refs,period])
        body='*'.join([*refs,period])
        rounding=funcs.get(detail['rounding'])
        if rounding: body=f'{rounding}({body},0)'
        expr=f'IF(AND(COUNT({operands})={len(refs)+1},MIN({operands})>=0),{body},IF(ISBLANK({fallback}),"",{fallback}))'
        formula(ws,target+str(idx),expr,n(item.get(key)))


def write_v3_row_inputs(ws, calc, row, item, result, formula, ranges, net_mode):
    months = item.get('monthly_sales') or {}
    labels = item.get('month_labels') or list(months)
    if isinstance(months, dict) and len(labels) == 6:
        for col, label in enumerate(labels, 14):
            literal(calc.cell(row, col), months.get(label), True)
        literal(calc.cell(row, 20), ' / '.join(map(str, labels)))
        for target, start, field in [('AE','Q','avg_sales_3m'),('AF','N','avg_sales_6m')]:
            if field in item.get('v4_supplied_averages',()):
                literal(ws[f'{target}{row}'],item.get(field),True)
                continue
            source = f"'计算依据'!{start}{row}:S{row}"
            invalid = f'OR(COUNT({source})+COUNTBLANK({source})<>COLUMNS({source}),MIN({source})<0)'
            expr = f'IF({invalid},"月销量无效，请核对六个月明细",IF(COUNT({source})=0,"",AVERAGE({source})))'
            cached = item.get(field)
            numeric = n(cached)
            formula(ws, f'{target}{row}', expr, numeric if numeric is not None else cached)
    if net_mode == 'COMPONENTS':
        literal(calc.cell(row, 27), item.get('demand_deduction_qty'), True)
        demand = f"'计算依据'!AA{row}"
        expr = f'IF(COUNT(AJ{row},AW{row},AX{row},{demand})=4,AJ{row}+AW{row}+AX{row}-{demand},"")'
        formula(ws, f'E{row}', expr, n(item.get('net_supply_before_plan')))
    base = f"'计划审核结果'!B{row}&'计划审核结果'!AM{row}"
    override = result.get('override')
    match_code = f'MATCH(TRUE,INDEX(EXACT(A{row},{ranges["override_codes"]}),0),0)'
    lookup = f'IFERROR(INDEX({ranges["override_types"]},{match_code}),"")'
    formula(calc, f'Z{row}', lookup, override)
    for pos, (key, _) in enumerate(CLASS_GROUPS):
        text = base + (f"&'计划审核结果'!AB{row}" if key == 'maintenance' else '')
        words = ranges[key]
        raw = f'{get_column_letter(21+pos)}{row}'
        match = f'SUMPRODUCT(--({words}<>""),--ISNUMBER(FIND(LOWER({words}),LOWER({text}))))>0'
        hit = bool(result.get('matched_keywords', {}).get(key))
        formula(calc, raw, match, hit)
        formula(calc, f'{get_column_letter(2+pos)}{row}', f'IF(Z{row}="",--{raw},--(Z{row}="{key}"))',
                int(override == key if override else hit))


APPROVALS = frozenset(('APPROVED','EXCEPTION_APPROVED','BATCH_APPROVED'))
EXECUTION_FORMAT = 1
EXECUTION_COLUMNS = [('plan_outcome','整单结论'),('executable_sea','本版可执行海运量'),('executable_air','本版可执行空运量')]
ARCHIVE_COLUMNS = [('historical_sea','历史核准海运量（旧规则）'),('historical_air','历史核准空运量（旧规则）')]


def execution_basis(state, rows, current):
    """Use the complete version before selecting any visible output rows."""
    statuses = [(row.get('decision') or {}).get('status') for row in rows]
    all_approved = bool(statuses) and all(status in APPROVALS for status in statuses)
    approved = state=='APPROVED' and all_approved and current
    split = state=='RELEASED_WITH_RETURNS' and any(s in APPROVALS for s in statuses) and any(s in ('REJECTED','RETURNED') for s in statuses) and all(s in APPROVALS or s in ('REJECTED','RETURNED') for s in statuses)
    label = {'RELEASED_WITH_RETURNS':'批准行已放行，其余退回修改','DRAFT':'草稿','SUBMITTED':'待复审','IN_REVIEW':'复审中','RETURNED':'整单退回','VOID':'已作废',
             'APPROVED':'整单通过','REJECTED':'整单不批准','PARTIALLY_APPROVED':'历史结案（旧规则）'}.get(state,'待核实')
    if state=='APPROVED' and not approved:
        label = '历史版本（整单通过）' if not current else '整单记录待核'
    return {'state':state,'current':current,'total':len(statuses),'has_review':any(statuses),'executable':approved or split,'label':label}


def old_export_requires_refresh(payload, result, full_version=None):
    if result.get('execution_format')==EXECUTION_FORMAT:
        return False
    state = (payload.get('metadata') or {}).get('版本状态')
    if state=='PARTIALLY_APPROVED':
        return True
    if state=='APPROVED':
        rows=full_version.items if full_version else payload.get('items',[])
        return any((row.get('decision') or {}).get('status') in ('REJECTED','RETURNED') for row in rows)
    # In the old format REJECTED could carry signed positive quantities on approved rows.
    return state=='REJECTED' and any((row.get('decision') or {}).get('status') in APPROVALS and
        any((n(row['input'].get(k)) or 0)>0 for k in ('sea_plan_qty','air_plan_qty'))
        for row in payload.get('items',[]))


def export_workbook(payload, files=None, *, append_activity=None):
    package=payload.get('rule_package')
    if not package:
        raw=payload.get('metadata',{}).get('规则参数')
        results = [row['result'] for row in payload['items']]
        model = MODEL_V3 if any('turnover_warning' in r for r in results) else MODEL_V2 if any('advice' in r for r in results) else '0804'
        package=json.loads(raw) if raw else default_package(model)
        if not raw and model == MODEL_V3 and not any(r.get('v3_revision') for r in results):
            package.pop('v3_revision', None)  # Historical export jobs predate rule-package capture.
    wb=Workbook();ws=wb.active;ws.title='计划审核结果';meta=wb.create_sheet('版本与来源');params=wb.create_sheet('规则参数');calc=wb.create_sheet('计算依据')
    wb.calculation=CalcProperties(calcMode='auto',fullCalcOnLoad=True,forceFullCalc=True)
    current_v4 = package.get('model')=='V4'
    v3 = current_v4 or package.get('model') == MODEL_V3
    current_v3 = corrected_v3(package)
    november_30 = is_v3_1130(package)
    v2 = v3 or package.get('model')==MODEL_V2
    columns = COLS
    if v2:
        labels = {'pipeline_days':'净库存周转（天）', 'future_days':'补货后周转（天）'}
        columns = [(k, labels.get(k, title)) for k,title in COLS] + V2_COLUMNS
    if v3:
        columns += [('future_fleet_qty','未来装车量'), ('turnover_warning','周转预警（公式）')]
    metadata = payload.get('metadata',{})
    state = metadata.get('版本状态')
    basis = payload.get('execution')
    if not basis:
        # Jobs queued before this format have no proof of their complete, current version.
        basis = execution_basis(state,[],False)
        if state=='APPROVED':
            basis['label']='归档导出（整单通过，执行量待核）'
    if metadata.get('复审负责人') or state in ('IN_REVIEW','APPROVED','REJECTED','PARTIALLY_APPROVED','RELEASED_WITH_RETURNS','RETURNED') or any(row.get('return_reason') for row in payload['items']):
        columns = [*columns, ('return_reason','上轮退回原因')]
    reviewed_draft = state=='DRAFT' and (basis['has_review'] or any(row.get('return_requested') for row in payload['items']))
    if reviewed_draft or state in ('SUBMITTED','IN_REVIEW','APPROVED','REJECTED','PARTIALLY_APPROVED','RELEASED_WITH_RETURNS','RETURNED','VOID'):
        columns = [*columns, *EXECUTION_COLUMNS]
    if state=='PARTIALLY_APPROVED':
        columns = [*columns, *ARCHIVE_COLUMNS]
    if current_v3:
        columns += [('current_sales','当月销量（必填）'),('shortage_qty','缺货数量（必填）')]
    if november_30:
        columns = [(key,'未清周转（天）' if key=='pipeline_days' else label) for key,label in columns]
        columns.append(('open_order_net_qty','未清（在途+在订-缺货）'))
    if current_v4:
        columns += [('local_abc','本地ABC'),('large_value_flag','高单价大体积识别')]
    if any(row.get('return_feedback') for row in payload['items']):
        columns = [*columns, ('feedback_version','退回意见版本'), ('feedback_author','退回意见人'),
                   ('feedback_at','退回意见时间'), ('feedback_reason','历史退回意见'),
                   ('feedback_category','历史退回原因类别')]
    columns = [*columns, ('material_tags','特殊物料标签')]
    column_letters = {key:get_column_letter(index) for index,(key,_) in enumerate(columns,1)}
    ws.append([label for _,label in columns]);params.append(['参数','值','字段'])
    param_refs={}
    for key,value in package['params'].items():
        params.append([PARAM_LABELS.get(key,key),value,key]);literal(params.cell(params.max_row,2),value,True);param_refs[key]=f"'规则参数'!$B${params.max_row}"
    calc.append(['物料号','小件命中','不备货命中','人工类命中','保养件命中','危包命中','规则分支（公式）','原始下限（公式）','原始上限（公式）','数据错误（公式）','海运下界（公式）','海运上界（公式）','海运范围可行（公式）'])
    v3_ranges = write_v3_rule_inputs(params, calc, package) if v3 else {}
    caches={'xl/worksheets/sheet1.xml':{},'xl/worksheets/sheet4.xml':{}}
    formula_fill=PatternFill('solid',fgColor='E7F1FB')
    def formula(sheet,coord,text,value):
        sheet[coord]='='+text
        if sheet is ws and v3: sheet[coord].fill=formula_fill
        caches['xl/worksheets/sheet1.xml' if sheet is ws else 'xl/worksheets/sheet4.xml'][coord]=value
    for idx,row in enumerate(payload['items'],2):
        i=effective_input(row);r=row['result'];d=row.get('decision') or {};o=row.get('submission_override') or {}
        defaults = {} if r.get('basis_pending') else {'quantity_step':1,'uom':'PCS'}
        values={**defaults,**i,**r,'decision':decision_label(d,payload.get('metadata',{}).get('版本状态'),row.get('return_requested')),'reviewer_name':d.get('reviewer_name'),'review_reason':d.get('reason'),'review_reason_code':d.get('reason_code'),
            'source_file':i.get('source',{}).get('file'),'source_row':i.get('source',{}).get('row'),'plan_file':i.get('plan_source',{}).get('file'),'plan_row':i.get('plan_source',{}).get('row'),
            'original_status':r['quantity_status'],'original_data':r['data_status'],'original_lower':r['lower'],'original_upper':r['upper'],'original_future':r['future_qty'],
            'submission_reason':o.get('reason'),'submission_user':o.get('user_name'),'submission_at':o.get('at'),'final_exception':d.get('reason') if d.get('forced') else None,
            'pipeline_days':None,'future_days':None,'is_key_model':'是' if i.get('is_key_model') is True else '否' if i.get('is_key_model') is False else None}
        values['material_tags'] = '、'.join(material_tags(row, package, source=i)) or None
        values['plan_outcome'] = basis['label']
        for transport in ('sea','air'):
            qty=n(i.get(transport+'_plan_qty'))
            approved_line=d.get('status') in APPROVALS
            values['executable_'+transport] = qty if basis['executable'] and approved_line and state in ('APPROVED','RELEASED_WITH_RETURNS') else 0
            if state=='PARTIALLY_APPROVED':
                values['historical_'+transport] = qty if approved_line else 0 if d.get('status')=='REJECTED' else None
        values['return_reason'] = row.get('return_reason')
        history = row.get('return_feedback')
        if history:
            values.update(feedback_version=f"V{history['seq']}", feedback_author=history.get('reviewer_name'),
                          feedback_at=history.get('reviewed_at'), feedback_reason=note(history),
                          feedback_category=REASON_LABELS.get(history.get('reason_code'), history.get('reason_code')))
        if november_30 and not r.get('basis_pending'):
            for key in ('on_hand_qty','fleet_qty','open_order_net_qty'):
                if values.get(key) in ('',None) and (key!='open_order_net_qty' or i.get('source_schema') in OPEN_SCHEMAS):
                    values[key]=0
        for col,(key,_) in enumerate(columns,1):
            v=values.get(key)
            if key in ('reason_code','review_reason_code') and isinstance(v,str):v=REASON_LABELS.get(v,v)
            if key=='manual_flags':v='；'.join(FLAG_LABELS.get(f,f) for f in v or [])
            if key in ('quantity_status','review_mode','data_status','decision','original_status','original_data'):v=TEXT.get(v,v)
            literal(ws.cell(idx,col),v,key in NUMERIC or key in ('vehicle_parc','future_fleet_qty','executable_sea','executable_air','historical_sea','historical_air','current_sales','shortage_qty','open_order_net_qty'))
        if v3: write_target_formulas(ws,calc,idx,row,formula)
        if r.get('basis_pending'):
            literal(calc.cell(idx,1),i['material_code'])
            continue
        hits=r.get('matched_keywords',{});override=r.get('override')
        flags=[override==key if override else bool(hits.get(key)) for key in ('small','no_stock','manual','maintenance','dangerous')]
        for col,value in enumerate([i['material_code'],*[int(v) for v in flags]],1): calc.cell(idx,col,value)
        calc.cell(idx,1).data_type='s'
        if v3:
            write_v3_row_inputs(ws, calc, idx, i, r, formula, v3_ranges, None if november_30 else payload.get('net_mode'))
            mode = f'IF(\'计算依据\'!B{idx}=1,"免数量审核",IF(\'计算依据\'!D{idx}=1,"人工判断","规则计算"))'
            formula(ws, f'J{idx}', mode, TEXT[r['review_mode']])
        R=lambda c:f"'计划审核结果'!{c}{idx}"
        P=lambda k:param_refs[k]
        g,m,x,y,w,key,step,t,sea,air=map(R,('AD','AG','T','U','AK','AC','AL','E','C','D'))
        fixed=f'IF({R("AB")}="A",{P("fixed_ab")},IF({R("AB")}="B",{P("fixed_ab")},{P("fixed_non_ab")}))'
        if current_v4:
            grade=R('AB');local=R(column_letters['local_abc'])
            audit_grade=f'IF(OR({grade}="A",{grade}="B",{grade}="C",{grade}="D"),{grade},{local})'
            fixed=f'IF(OR({audit_grade}="A",{audit_grade}="B"),{P("fixed_ab")},{P("fixed_non_ab")})'
            from .v4_excel import label_formula
            formula(ws,column_letters['large_value_flag']+str(idx),label_formula(f"'计算依据'!AI{idx}",f"'计算依据'!AJ{idx}",
                P('high_price_usd'),P('medium_price_usd'),P('large_volume_cm3')),r.get('large_value_flag',''))
        ratio_test = f'MAX({x},{y})>{P("target_ratio_threshold")}*MIN({x},{y})' if v2 else f'{x}>{P("target_ratio_threshold")}*{y}'
        regular=f'IF(COUNT({m},{x})<>2,"",IF({m}=0,IF(ISNUMBER({g}),IF({g}<{P("fleet_low_threshold")},"UK-R06","UK-R07"),""),IF(ISNUMBER({y}),IF({ratio_test},"UK-R08","UK-R09"),"")))'
        maintenance=f'IF(COUNT({g},{m})<>2,"",IF(OR({g}<{P("fleet_low_threshold")},{m}=0),"UK-R03","UK-R04"))'
        danger=f'AND(F{idx}=1,NOT(AND(ISNUMBER({g}),{g}>{P("dangerous_fleet_threshold")},ISNUMBER({w}),{w}>0)))'
        branch=f'IF(B{idx}=1,"UK-R01",IF(C{idx}=1,"UK-R02",IF(AND(D{idx}=1,COUNT({g},{m},{x},{y})<>4),"",IF(E{idx}=1,{maintenance},IF({danger},IF(ISNUMBER({g}),"UK-R05",""),{regular})))))'
        formula(calc,f'G{idx}',branch,r.get('rule_id') or '')
        lo={'01':'0','02':'0','03':f'MIN({P("maintenance_fixed")},{g}*{P("maintenance_fleet_low_ratio")})','04':f'{m}*{P("maintenance_lower_months")}','05':f'MIN({g}*{P("dangerous_ratio")},{P("dangerous_fixed")})','06':fixed,'07':f'MIN({x},{fixed})','08':f'MIN({x},{y})','09':f'MIN({x},{y})'}
        hi={'01':P('small_display_upper'),'02':'0','03':f'MAX({P("maintenance_fixed")},{g}*{P("maintenance_fleet_low_ratio")})','04':f'MAX({m}*{P("maintenance_upper_months")},{g}*{P("maintenance_fleet_high_ratio")})','05':f'MAX({g}*{P("dangerous_ratio")},{P("dangerous_fixed")})','06':f'MAX({x},{fixed})','07':f'MAX({x},{fixed})','08':f'{m}*IF({key}="是",{P("upper_months_key")},{P("upper_months_non_key")})','09':f'MAX({x},{y})'}
        if v2:
            hi['08'] = f'MAX({hi["08"]},MIN({x},{y}))'
        for col,choices,cached in [('H',lo,r.get('lower_raw')),('I',hi,r.get('upper_raw'))]:
            expr='""'
            for code,body in reversed(list(choices.items())):expr=f'IF(G{idx}="UK-R{code}",{body},{expr})'
            formula(calc,f'{col}{idx}',expr,n(cached))
        avg_expr=f'MAX(AE{idx},AF{idx})' if november_30 else f'IF(COUNT(AE{idx},AF{idx})=2,MAX(AE{idx},AF{idx}),"")'
        formula(ws,f'AG{idx}',avg_expr,n(r.get('m')))
        supply_col = 'AJ' if v3 and not current_v3 else 'D'
        supply_ref = R(supply_col)
        if november_30:
            open_ref = column_letters['open_order_net_qty']+str(idx)
            pre = n(values.get('open_order_net_qty'))
            stock = n(values.get('on_hand_qty'))
            net = pre+stock if pre is not None and stock is not None else None
            formula(ws,f'E{idx}',f'IF(COUNT(AJ{idx},{open_ref})=2,AJ{idx}+{open_ref},"")',net)
        formula(ws,f'F{idx}',f'IF(COUNT(E{idx},C{idx},{supply_col}{idx})=3,E{idx}+C{idx}+{supply_col}{idx},"")',n(r.get('future_qty')))
        for col,raw in [('G','H'),('H','I')]:
            ref=f"'计算依据'!{raw}{idx}"
            rounded=f'ROUND(ROUND({ref},10),0)'
            if current_v4 and col=='G':
                rounded=f'IF(\'计算依据\'!C{idx}=1,0,MAX({minimum_stock(package)},{rounded}))'
            formula(ws,f'{col}{idx}',f'IF(ISNUMBER({ref}),{rounded},"")',n(r.get('lower' if col=='G' else 'upper')))
        # Live validation for source fields. Missing optional values stay distinct from zero.
        errors=[f'{R("A")}=""',f'AND({R("B")}="",{R("AM")}="")',f'COUNT({t},{sea},{air},{step})<>4',f'{sea}<0',f'{air}<0',f'{step}<=0',f'ROUND({sea}/{step},10)<>ROUND({sea}/{step},0)',f'ROUND({air}/{step},10)<>ROUND({air}/{step},0)',f'{w}>1',f'AND(G{idx}="",D{idx}<>1)',f'AND(G{idx}="UK-R08",{key}<>"是",{key}<>"否")',f'AND(ISNUMBER({R("G")}),ISNUMBER({R("H")}),{R("G")}>{R("H")})']
        if current_v4: errors.pop()  # Historical V4 results keep their original quantity comparison.
        for field in ('AD','AE','AF','AK','T','U') + (('AJ','BA') if v2 else ()):
            ref=R(field);errors.append(f'AND({ref}<>"",OR(NOT(ISNUMBER({ref})),{ref}<0))')
        if current_v3:
            for field in ('current_sales','shortage_qty'):
                ref = R(column_letters[field])
                errors.append(f'OR(NOT(ISNUMBER({ref})),{ref}<0)')
        elif v3:
            errors.append(f'NOT(ISNUMBER({supply_ref}))')
        errors.append('AND('+','.join(f'{R("AY")}<>"{u}"' for u in ('PCS','EA','SET','L','KG','M'))+')')
        formula(calc,f'J{idx}','IFERROR(OR('+','.join(errors)+'),TRUE)',r['data_status']=='ERROR')
        error=f"'计算依据'!J{idx}";manual=f"OR('计算依据'!B{idx}=1,'计算依据'!D{idx}=1)"
        bounds_decision=f'IF(F{idx}<G{idx},"偏少",IF(F{idx}>H{idx},"偏多","合理"))'
        if november_30:
            bounds_decision=f'IF(AND(N(AD{idx})=0,N(BA{idx})=0),"待核实",{bounds_decision})'
        formula(ws,f'I{idx}',f'IF({error},"无法计算",IF({manual},"不适用",{bounds_decision}))',TEXT[r['quantity_status']])
        branch_ref=f"'计算依据'!G{idx}"
        warn=f'OR(AND(OR({branch_ref}="UK-R06",{branch_ref}="UK-R07",{branch_ref}="UK-R08",{branch_ref}="UK-R09"),AB{idx}=""),AND(OR({branch_ref}="UK-R08",{branch_ref}="UK-R09"),OR(AK{idx}="",AK{idx}=0),T{idx}=0))'
        formula(ws,f'K{idx}',f'IF({error},"数据错误",IF({warn},"需关注","有效"))',TEXT[r['data_status']])
        usable=not r['errors'] and r['review_mode']=='AUTO' and r['quantity_status']!='VERIFY';low=high=None
        if usable:
            base=(net if november_30 else n(i['net_supply_before_plan']))+n(i['on_hand_qty' if supply_col=='AJ' else 'air_plan_qty']);st=n(i.get('quantity_step',1))
            low=(max(Decimal(0),n(r['lower'])-base)/st).to_integral_value(rounding=ROUND_CEILING)*st
            high=((n(r['upper'])-base)/st).to_integral_value(rounding=ROUND_FLOOR)*st
        gate=f'OR(J{idx},B{idx}=1,D{idx}=1)'
        if november_30: gate=f'OR({gate},{R("I")}="待核实")'
        formula(calc,f'K{idx}',f'IF({gate},"",ROUNDUP(MAX(0,{R("G")}-{t}-{supply_ref})/{step},0)*{step})',low)
        formula(calc,f'L{idx}',f'IF({gate},"",INT(({R("H")}-{t}-{supply_ref})/{step})*{step})',high)
        formula(calc,f'M{idx}',f'IF(COUNT(K{idx},L{idx})=2,L{idx}>=K{idx},FALSE)',r['sea_feasible'] is True)
        a,b,c=(f"'计算依据'!{col}{idx}" for col in ('K','L','M'))
        formula(ws,f'M{idx}',f'IF(COUNT({a},{b})<>2,"",IF({c},MIN(MAX(C{idx},{a}),{b}),0))',n(r.get('suggested_sea_qty')))
        formula(ws,f'N{idx}',f'IF(COUNT({a},{b})<>2,"",IF({c},0,MAX(0,E{idx}+{supply_col}{idx}-H{idx})))',n(r.get('residual_excess')))
        if v2:
            timing_col=column_letters['open_order_net_qty'] if november_30 else 'E'
            for column, field, source, factor in (('BB','on_hand_months','AJ',1), ('AH','pipeline_days',timing_col,30), ('AI','future_days','F',30)):
                qty = f'{source}{idx}'
                expr = f'IF(NOT(ISNUMBER(AG{idx})),"",IF(AG{idx}=0,"无销量",IF(ISNUMBER({qty}),{qty}/AG{idx}*{factor},"")))'
                formula(ws, f'{column}{idx}', expr, '无销量' if n(r.get('m'))==0 else n(r.get(field)))
            small = f"'计算依据'!B{idx}=1"
            maintenance = f"'计算依据'!E{idx}=1"
            timing_qty=timing_col+str(idx)
            small_result = f'IF(COUNT({timing_qty},AF{idx})<2,"",IF(AND({timing_qty}>={P("small_delay_qty")},AF{idx}=0),"是","否"))'
            if november_30:
                small_result=f'IF(ISNUMBER({timing_qty}),IF(AND({timing_qty}>={P("small_delay_qty")},N(AF{idx})=0),"是","否"),"")'
            parc = f'IF(BA{idx}="",N(AD{idx}),N(BA{idx}))' if v3 else f'N(BA{idx})'
            excluded = f'OR({maintenance},{parc}<{P("delay_vehicle_parc")},AND(ISNUMBER(AG{idx}),AG{idx}=0))'
            gate = f'AND(AJ{idx}>ROUND(AG{idx}*{P("delay_on_hand_months")},10),{timing_qty}>ROUND(AG{idx}*{P("delay_net_months")},10))'
            if november_30:
                # Compare quantities with the exact sales totals. Dividing first can
                # turn exactly nine months into a false high-cover warning in Excel.
                total_ref, count_ref = f"'计算依据'!AG{idx}", f"'计算依据'!AH{idx}"
                monthly=i.get('monthly_sales') or {}; labels=i.get('month_labels') or []
                calc['AG1']='周转比较 · 销量合计'; calc['AH1']='周转比较 · 月份数'
                if len(labels)==6:
                    sel=f'AND(ISNUMBER({R("AE")}),{R("AE")}>=N({R("AF")}))'
                    window=labels[-3:] if (n(i.get('avg_sales_3m')) or 0)>=(n(i.get('avg_sales_6m')) or 0) and n(i.get('avg_sales_3m')) is not None else labels
                    sales=[n(monthly.get(month)) for month in window]
                    formula(calc,'AG'+str(idx),f'IF({sel},SUM(Q{idx}:S{idx}),SUM(N{idx}:S{idx}))',sum(v for v in sales if v is not None))
                    formula(calc,'AH'+str(idx),f'IF({sel},COUNT(Q{idx}:S{idx}),COUNT(N{idx}:S{idx}))',sum(v is not None for v in sales))
                else:
                    formula(calc,'AG'+str(idx),R('AG'),n(r.get('m')))
                    calc['AH'+str(idx)]=1
                gate=f'AND(AJ{idx}*{count_ref}>{total_ref}*{P("delay_on_hand_months")},{timing_qty}*{count_ref}>{total_ref}*{P("delay_net_months")})'
            ordinary = f'IF({excluded},"否",IF(COUNT(AJ{idx},{timing_qty},AG{idx})<>3,"",IF({gate},"是","否")))'
            formula(ws, f'BC{idx}', f'IF({small},{small_result},{ordinary})', {True:'是',False:'否'}.get(r.get('delay_replenishment')))
            gap = f'IF(I{idx}="偏多",F{idx}-H{idx},G{idx}-F{idx})'
            amount = f'TEXT({gap},IF(MOD({gap},1)=0,"#,##0","#,##0.##########"))'
            unit = f'IF(OR(AY{idx}="PCS",AY{idx}="EA"),"pcs",AY{idx})'
            quantity = f'IF(I{idx}="合理","备货合理",IF(I{idx}="偏多","备货多，建议减少","备货少，建议增加")&{amount}&{unit})'
            if november_30:
                quantity=f'IF(I{idx}="待核实","没有装车量，建议核实后备货",{quantity})'
            advice = f'IF(I{idx}="无法计算","计划数据异常，请核实",IF({small},"小件免审核",IF(J{idx}="人工判断","用品精品，按市场需求人工判断",{quantity})))'
            advice += f'&IF(BC{idx}="是","；建议延迟补货","")'
            if v3:
                low_limit = f'ROUND(AG{idx}*{P("turnover_low_months")},10)'
                high_limit = f'ROUND(AG{idx}*{P("turnover_high_months")},10)'
                warning = f'IF(OR({small},COUNT(F{idx},AG{idx})<>2,AG{idx}<=0),"",IF(F{idx}<{low_limit},"周转过低",IF(F{idx}>{high_limit},"周转过高","")))'
                if november_30:
                    supply=f'F{idx}*{count_ref}'
                    warning=f'IF(OR({small},COUNT(F{idx},AG{idx})<>2,AG{idx}<=0),"",IF({supply}<{total_ref}*{P("turnover_low_months")},"周转过低",IF({supply}>{total_ref}*{P("turnover_high_months")},"周转过高","")))'
                if current_v4:
                    warning=f'IF(OR({small},COUNT(F{idx},AG{idx})<>2,AG{idx}<=0),"",IF(F{idx}/AG{idx}<{P("turnover_low_months")},"周转过低",IF(F{idx}/AG{idx}>{P("turnover_high_months")},"周转过高","")))'
                formula(ws, f'BG{idx}', warning, r.get('turnover_warning'))
                advice += f'&IF(BG{idx}="","","；"&BG{idx}&"预警")'
                # Keep the flags in the same order as the review engine, including raw keyword collisions.
                helper = lambda col: f"'计算依据'!{col}{idx}"
                regular = f'AND({helper("B")}=0,{helper("C")}=0,NOT(AND({helper("D")}=1,COUNT(AD{idx},AG{idx},T{idx},U{idx})<>4)),{helper("E")}=0,NOT(AND({helper("F")}=1,NOT(AND(AD{idx}>{P("dangerous_fleet_threshold")},AK{idx}>0)))))'
                flags = [('COLLISION',f'AND({helper("Y")},OR({helper("U")},{helper("W")},{helper("X")}))'),
                         ('AIR',f'AND(ISNUMBER(D{idx}),D{idx}>0)'), ('MANUAL',f'J{idx}="人工判断"'),
                         ('ABC_MISSING',f'AND({regular},AB{idx}="")'),
                         ('MISSING_RATE',f'AND(OR({branch_ref}="UK-R08",{branch_ref}="UK-R09"),OR(AK{idx}="",AK{idx}=0),T{idx}=0)'),
                         ('NO_SEA_RANGE',f'AND(ISNUMBER({helper("K")}),ISNUMBER({helper("L")}),NOT({helper("M")}))')]
                if november_30: flags.append(('NO_FLEET',f'I{idx}="待核实"'))
                joined = '&'.join(f'IF({test},"；{FLAG_LABELS[flag]}","")' for flag,test in flags)
                formula(ws, f'L{idx}', f'MID({joined},2,32767)', '；'.join(FLAG_LABELS[k] for k in r['manual_flags']))
            formula(ws, f'BD{idx}', advice, r.get('advice'))
    metadata={**payload.get('metadata',{}),'公式说明':'未来库存、上下限、数量结论、月均销量最大值、建议海运及剩余超储包含Excel公式；自动重算。',
        '留档说明':'人工审批、审核时结果及分类命中是冻结记录。修改Excel数量或参数后的公式结果不会改变网页审批；应重新走提交和复审。',
        '分类与目标口径':'分类命中固定为当前审核版本；X/Y为上游提供值，不推测其来源公式。',
        '周转天数':'用户要求待确认口径后再计算；当前表头保留、单元格为空。'}
    if v2:
        metadata['周转天数'] = '月均销量取近三个月与近半年月均的较大值。净库存及补货后库存按每月30天折算；未来库存含本次海运和空运。'
    if v3:
        supply_description = '审核前净额＋海运计划＋空运计划' if current_v3 else '在库数量＋审核前净额＋海运计划'
        if november_30: supply_description='在库数量＋未清（在途＋在订－缺货）＋海运计划＋空运计划'
        metadata['周转天数'] = f'V3 未来库存＝{supply_description}。补货后周转天数＝未来库存÷最大月均销量×30。'
        metadata['公式说明'] = '浅蓝色单元格包含公式。月均销量、自动目标、数量和周转判断按本版标准重算。核定更换率来自本版物料主数据。'
        metadata['留档说明'] = '人工决定、核准数量和审核时结果按提交版本留档。'
        metadata['分类与目标口径'] = '物料按本仓绑定的标准匹配。按储备月数计算的目标保留公式，来源目标保留原值。'
    if state:
        metadata['整单结论'] = basis['label']
        if state in ('APPROVED','REJECTED','PARTIALLY_APPROVED'):
            metadata['终审结果'] = basis['label']
        metadata['执行口径'] = '本轮已批准行可按核准数量备料，退回行执行量为 0。' if state=='RELEASED_WITH_RETURNS' else '本版海运和空运计划为申报数量。可执行量见对应列，历次已放行物料见计划备料清单。'
        if state=='PARTIALLY_APPROVED':
            metadata['旧规则留档'] = '历史核准量保留当时的逐行决定。本版本全部物料的可执行量为 0。'
    for k,v in metadata.items():literal(meta.cell(meta.max_row+1 if meta['A1'].value is not None else 1,1),k);literal(meta.cell(meta.max_row,2),v)
    for sheet in (ws,params,calc):
        for cell in sheet[1]:cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='31263B')
        sheet.freeze_panes='C2' if sheet is ws else 'B2';sheet.auto_filter.ref=sheet.dimensions
        for col in range(1,sheet.max_column+1):sheet.column_dimensions[get_column_letter(col)].width=20
    for col in ('B','O','P','S','AS','AV'):ws.column_dimensions[col].width=34
    if v2: ws.column_dimensions['BD'].width = 46
    ws.column_dimensions[column_letters['material_tags']].width = 36
    ws.column_dimensions['AH'].width=34;ws.column_dimensions['AI'].width=34
    meta.column_dimensions['A'].width=25;meta.column_dimensions['B'].width=105;params.column_dimensions['A'].width=30
    from .export_layout import add_business_sheet
    outcome_columns=[pair for pair in EXECUTION_COLUMNS+ARCHIVE_COLUMNS if pair[0] in column_letters]
    caches,description=add_business_sheet(wb,payload,files,column_letters,ws,calc,caches,v3,v2,literal,outcome_columns,november_30)
    meta.append(['审核主表版式',description])
    if append_activity is not None:
        append_activity(wb)
    content = cached_book(wb,caches)
    if (payload.get('rule_package') or {}).get('model') == 'V4':
        from .plan_reference_excel import finish_reference_sheets
        numbers = tuple(wb.sheetnames.index(name) + 1 for name in ('价格', '体积'))
        content = finish_reference_sheets(content, payload, numbers)
    return content
