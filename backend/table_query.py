"""One table contract for paging, selection, and workbook export."""
import json
import operator
import re
from collections import Counter
from fastapi import HTTPException
from .adapters import MAX_ROWS
from .rules import number, FLAG_LABELS, submission_issues
from .material_tags import TAG_COLUMNS, material_tags, with_material_matches
from .exceptions import approval_status, business_warnings
from .governance import effective_input
from .return_feedback import review_note

COLUMNS = [
 ('material_code','物料号','text'),('material_name','物料名称','text'),('material_abc','物料分类ABC','enum'),('vehicle_model','车型','text'),
 ('net_supply_before_plan','审核前净额','number'),('open_order_net_qty','未清数量','number'),('sea_plan_qty','海运计划','number'),('air_plan_qty','空运计划','number'),
 ('future_qty','未来库存','number'),('lower','库存下限','number'),('upper','库存上限','number'),
 ('status','系统结论','enum'),('attention','人工关注','text'),('m','月均销量最大值','number'),
 ('on_hand_months','在库周转（月）','number'),('pipeline_days','净库存周转（天）','number'),('future_days','补货后周转（天）','number'),
 ('turnover_warning','周转预警','enum'),('future_fleet_qty','未来装车量','number'),
 ('delay_replenishment','建议延迟补货','enum'),('advice','审批建议','text'),('vehicle_parc','备件保有量','number'),('source_note','来源备注','text'),('is_key_model','是否重点车型','enum'),
 ('avg_sales_3m','三个月月均销量','number'),('avg_sales_6m','六个月月均销量','number'),('fleet_qty','装车量','number'),
 ('on_hand_qty','在库数量','number'),('in_transit_qty','在途数量','number'),('on_order_qty','在订数量','number'),
 ('replacement_rate','稳态更换率','number'),('replacement_target','更换率目标库存','number'),('sales_target','销量目标库存','number'),
 ('decision','复审决定','enum'),('reason','计划说明','text'),('air_reason','空运说明','text'),('override','提交与终审记录','enum'),
 ('local_abc','本地ABC','enum'),('material_type','物料类型','text'),('large_value_flag','高单价大体积识别','text'),
 *((f'month{i}',f'第{i+1}月销量','number') for i in range(6)),
 ('current_sales','当月销量','number'),('shortage_qty','缺货','number'),('maintenance','保养件','enum'),('small','小件','enum'),
 ('sales_trend','销量趋势','enum'),('air_allowed','是否可以空运','enum'),
 ('quantity_status','计划是否合理','enum'),('adjusted_plan','海运调整后数量','number'),
 ('adjusted_air','空运调整后数量','number'),
 ('adjusted_decision','调整后是否同意','enum'),('review_note','备注','text')]
TYPES={k:t for k,_,t in COLUMNS}
# Prior clients can still query this derived value, but it is no longer a display column.
TYPES['order_total'] = 'number'
STATUS={'WITHIN':'合理','BELOW':'偏少','ABOVE':'偏多','ERROR':'数据错误','PENDING':'待补数据','MANUAL':'人工判断','EXEMPT':'免数量审核','UNAVAILABLE':'无法计算','NOT_APPLICABLE':'不适用'}
NUMBER_OPS = {'eq':operator.eq, 'ne':operator.ne, 'gt':operator.gt, 'ge':operator.ge, 'lt':operator.lt, 'le':operator.le}
STATUS['VERIFY']='待核实'
TEXT_OPS = {'eq':operator.eq, 'ne':operator.ne, 'contains':operator.contains, 'not_contains':lambda v, t:t not in v,
            'starts':str.startswith, 'ends':str.endswith}

# Text filters, selections and exports must compare the same words shown in the table.
# Enum filters always use the original option value in either language.
_GENERATED_TEXT_EN = {
    '空运必要性待确认': 'Confirm the need for air freight',
    '特殊分类重叠': 'Special classifications overlap',
    '缺更换率且目标为零': 'Missing replacement rate and zero stock target',
    '仅调整海运无法达标': 'Adjusting sea freight alone cannot reach the target',
    '物料分类缺失': 'Missing material classification',
    '按市场需求人工判断': 'Assess market demand manually',
    '计划数据异常，请核实': 'Check the plan data',
    '小件免审核': 'Small parts are exempt from quantity review',
    '用品精品，按市场需求人工判断': 'Assess accessory demand manually',
    '备货合理': 'Stock within range',
    '没有装车量，建议核实后备货': 'Verify the installed base before replenishing',
    '需人工复审': 'Manual review required',
    '建议延迟补货': 'Delay replenishment',
    '周转过低预警': 'Low stock cover alert',
    '周转过高预警': 'High stock cover alert',
}
_QUANTITY_ADVICE = re.compile(r'^(备货多，建议减少|备货少，建议增加)([\d,.]+)(.*)$')


def english_table_text(value):
    if not value:
        return ''
    parts = []
    for part in value.split('；'):
        match = _QUANTITY_ADVICE.fullmatch(part)
        if match:
            action, amount, unit = match.groups()
            prefix = 'Excess stock. Reduce by' if action == '备货多，建议减少' else 'Low stock. Increase by'
            parts.append(' '.join(v for v in (prefix, amount, unit) if v))
        else:
            parts.append(_GENERATED_TEXT_EN.get(part, part))
    return '; '.join(parts)


def numeric(v):
    try:return number(v)
    except ValueError:return None

def decision_label(decision, version_state=None, return_requested=False):
    status = (decision or {}).get('status')
    if status:
        return {'APPROVED':'已批准','BATCH_APPROVED':'整批通过','EXCEPTION_APPROVED':'例外批准','REJECTED':'不批准','RETURNED':'退回修改'}.get(status,status)
    if version_state == 'DRAFT':
        return '需修改' if return_requested else '未提交'
    if version_state in ('RETURNED','VOID','APPROVED','PARTIALLY_APPROVED','REJECTED'):
        return '未复审'
    return '待复审'


def display_row(row, version_state=None, package=None):
    i=effective_input(row);r=row['result'];d=row.get('decision') or {}
    status=r['data_status'] if r['data_status'] in ('ERROR','PENDING') else r['review_mode'] if r['review_mode']!='AUTO' else r['quantity_status']
    values={**i,**r,'status':STATUS.get(status,status),'attention':'；'.join(FLAG_LABELS.get(f,f) for f in r['manual_flags']),
            'is_key_model':'是' if i.get('is_key_model') is True else '否' if i.get('is_key_model') is False else None,
            'decision':decision_label(d, version_state, row.get('return_requested')),
            'override':'例外终审' if d.get('forced') else '提交时有提醒' if (row.get('submission_override') or {}).get('mode')=='advisory' else '带问题提交' if row.get('submission_override') else '无'}
    values['delay_replenishment'] = {True:'是', False:'否'}.get(r.get('delay_replenishment'))
    for key in ('on_hand_months', 'pipeline_days', 'future_days'):
        values[key] = r.get(key)
    months = i.get('monthly_sales') or {}
    for index, label in enumerate((i.get('month_labels') or list(months))[:6]):
        values[f'month{index}'] = months.get(label)
    for key in ('maintenance','small'):
        flag = r.get('override') == key if r.get('override') else bool((r.get('matched_keywords') or {}).get(key))
        values[key] = None if r.get('basis_pending') else ('是' if flag else '否')
    assessments = {'WITHIN':'是','ABOVE':'否','BELOW':'否','UNAVAILABLE':'数据异常','VERIFY':'待核实'}
    modes = {'EXEMPT':'免审核','MANUAL':'人工审核'}
    values['quantity_status'] = '待补资料' if r.get('basis_pending') else assessments.get(r['quantity_status'], modes.get(r['review_mode'],'待补资料'))
    values['review_note'] = review_note(row)
    from . import v4
    from .numbers import serial
    revision = row.get('quantity_revision')
    if revision:
        from .plans.quantities import planner_values
        sea, air = planner_values(row)
        values['sea_plan_qty'], values['air_plan_qty'] = revision['original']
    else:
        sea, air = v4.recorded_adjustments(row)
    values.update(adjusted_plan=sea, adjusted_air=air, adjusted_decision=None)
    if revision or r.get('v4_revision') or (package or {}).get('model') == 'V4' or sea is not None or air is not None:
        from .rules import TURNOVER_DEFAULTS
        params = (package or {}).get('params') or TURNOVER_DEFAULTS
        values['order_total'] = serial(v4.order_total(i, sea, air))
        if r.get('v4_revision') or (package or {}).get('model') == 'V4':
            values['adjusted_decision'] = v4.adjusted_advice(i, r, sea, params, air)
    if r.get('v4_revision') and not r.get('basis_pending') and numeric(r.get('m'))==0:
        values['on_hand_months']=values['future_days']='无销量'
    return values

def table_item(row, version_state, compact=False, package=None):
    row = with_material_matches(row, package)
    source = effective_input(row)
    values = display_row(row, version_state, package)
    tags = material_tags(row, source=source)
    if not compact:
        return {**row, 'material_tags':tags, 'input':source, 'table_values':values, 'approval_status':approval_status(row['result'])}
    # The drawer loads its own full item. Omit history, snapshots and repeated
    # calculation inputs from the paged table response, especially for 全部.
    input_keys = ('material_code','material_name','material_abc','large_value_flag','quantity_step','sea_plan_qty','air_plan_qty')
    result_keys = ('data_status','review_mode','quantity_status','m','advice','turnover_warning','delay_replenishment','matched_keywords','override')
    item = {key:row[key] for key in ('id','decision','return_requested','return_reason','return_response','quantity_revision','return_feedback') if key in row}
    if row.get('submission_override'):
        item['submission_override'] = {'mode':row['submission_override'].get('mode')}
    return {**item, 'material_tags':tags, 'input':{k:source[k] for k in input_keys if k in source},
            'result':{k:row['result'][k] for k in result_keys if k in row['result']},
            'table_values':{k:values[k] for k in TYPES if k in values}}

def parse_filters(filters):
    try:filters=json.loads(filters) if isinstance(filters,str) else filters or {}
    except (ValueError,TypeError):raise HTTPException(422,'表头筛选格式无效')
    if not isinstance(filters,dict) or set(filters)-set(TYPES):raise HTTPException(422,'筛选字段无效')
    for key,rule in filters.items():
        if key in TAG_COLUMNS and isinstance(rule, dict) and ('tags' in rule or 'tag_match' in rule):
            tags = rule.get('tags')
            if (not isinstance(tags, list) or not 1 <= len(tags) <= MAX_ROWS
                    or any(not isinstance(t, str) or len(t) > 32767 for t in tags)
                    or rule.get('tag_match', 'any') not in ('any', 'all')
                    or (rule.get('tag_match') == 'all' and '' in tags)):
                raise HTTPException(422, '特殊物料标签筛选无效')
            rule = {k:v for k,v in rule.items() if k not in ('tags', 'tag_match')}
        if isinstance(rule,dict) and 'conditions' in rule:
            terms=rule['conditions']
            if (set(rule)!={'conditions','join'} or TYPES[key]=='enum' or rule['join'] not in ('and','or')
                    or not isinstance(terms,list) or len(terms)!=2
                    or any(not isinstance(t,dict) or not t or set(t)-{'op','term','min','max','blank','lang','contains'} for t in terms)):
                raise HTTPException(422,'筛选条件无效')
            for term in terms:
                parse_filters({key:term})
            continue
        if not isinstance(rule,dict) or set(rule)-{'contains','values','min','max','blank','op','term','lang'}:raise HTTPException(422,'筛选条件无效')
        if 'lang' in rule and (key not in ('attention','advice') or rule['lang'] != 'en' or not isinstance(rule.get('op'), str) or rule['op'] not in TEXT_OPS):
            raise HTTPException(422, '筛选条件无效')
        if rule.get('blank') not in (None,'only','exclude'):raise HTTPException(422,'空值筛选无效')
        if 'values' in rule and (not isinstance(rule['values'],list) or len(rule['values'])>MAX_ROWS or any(not isinstance(v,str) or len(v)>32767 for v in rule['values'])):raise HTTPException(422,'筛选选项无效')
        if len(str(rule.get('contains','')))>200:raise HTTPException(422,'筛选文字过长')
        for bound in ('min','max'):
            if rule.get(bound) not in (None,'') and (TYPES[key]!='number' or numeric(rule[bound]) is None):raise HTTPException(422,'数值筛选范围无效')
        if rule.get('min') not in (None,'') and rule.get('max') not in (None,'') and numeric(rule['min'])>numeric(rule['max']):raise HTTPException(422,'筛选下限不能大于上限')
        if 'op' in rule or 'term' in rule:
            op, term = rule.get('op'), rule.get('term')
            if not isinstance(op, str) or term in ('', None) or not isinstance(term, (str, int, float)) or len(str(term)) > 200:
                raise HTTPException(422, '请填写有效筛选条件')
            if TYPES[key] == 'number':
                if op not in NUMBER_OPS or numeric(term) is None:
                    raise HTTPException(422, '数值比较条件无效')
            elif TYPES[key] != 'text' or op not in TEXT_OPS:
                raise HTTPException(422, '文字比较条件无效')
    return filters

def option_key(value, kind):
    if kind == 'number':
        n = numeric(value)
        if n is None: return ''
        if not n: return '0'
        normal = n.normalize()
        return format(normal,'f') if normal.adjusted() >= -12 else str(normal)
    return '' if value is None else str(value).strip().casefold()


def matches_rule(value, kind, rule):
    if 'conditions' in rule:
        combine = all if rule['join']=='and' else any
        return combine(matches_rule(value,kind,t) for t in rule['conditions'])
    if isinstance(value, tuple):
        return any(matches_rule(label, kind, rule) for label in value)
    if kind == 'number':
        value = numeric(value)
    if rule.get('lang') == 'en':
        value = english_table_text(value)
    elif isinstance(value, str):
        value = value.strip()
    blank = value in (None, '')
    if rule.get('blank') == 'only':
        return blank
    if blank and rule.get('blank') == 'exclude':
        return False
    text = '' if blank else str(value)
    if 'values' in rule and option_key(value,kind) not in rule['values']:
        return False
    if rule.get('contains') and str(rule['contains']).casefold() not in text.casefold():
        return False
    if rule.get('op'):
        if blank:
            return False
        if kind == 'number':
            return NUMBER_OPS[rule['op']](value, numeric(rule['term']))
        return TEXT_OPS[rule['op']](text.casefold(), str(rule['term']).strip().casefold())
    for key, compare in (('min', operator.ge), ('max', operator.le)):
        if rule.get(key) not in ('', None) and (blank or not compare(value, numeric(rule[key]))):
            return False
    return True

PURPOSES={'unanswered','trial','air','value','ABOVE','BELOW'}


def purpose_keys(row):
    from .quantity_review import trial_diff
    r=row['result']
    if row.get('return_response')=='unanswered':yield 'unanswered'
    if trial_diff(row):yield 'trial'
    if 'AIR' in r['manual_flags']:yield 'air'
    if r.get('large_value_flag') or row['input'].get('large_value_flag'):yield 'value'
    if r['quantity_status'] in ('ABOVE','BELOW'):yield r['quantity_status']


def review_group_keys(row):
    result=row['result']
    decision=(row.get('decision') or {}).get('status')
    yield 'all'
    yield 'reviewed' if decision else 'pending'
    yield result.get('quantity_status')
    yield result.get('review_mode')
    if business_warnings(row):yield 'attention'
    if result.get('delay_replenishment'):yield 'delay'
    if result.get('turnover_warning'):yield 'turnover'
    if row.get('return_requested'):yield 'returned'
    if row.get('return_feedback'):yield 'feedback'
    if decision=='REJECTED':yield 'rejected'
    if decision=='RETURNED':yield 'return_marked'


def review_group_progress(items):
    groups={}
    for row in items:
        stage='reviewed' if (row.get('decision') or {}).get('status') else 'pending'
        # Pinned extras use the same row criteria as query_items, before pagination.
        keys=set(review_group_keys(row))
        if 'AIR' in row['result']['manual_flags']:keys.add('air')
        if row.get('adjustment'):keys.add('modified')
        if row['result'].get('data_status')=='ERROR':keys.add('ERROR')
        abc=option_key(effective_input(row).get('material_abc'),'enum')
        if abc in ('a','b','c'):keys.add('abc:'+abc.upper())
        for key in keys:
            if key is None:continue
            if key not in groups:groups[key]={'reviewed':0,'pending':0}
            groups[key][stage]+=1
    return groups


# These columns directly mirror the merged input/result fields in display_row.
_SOURCE_COLUMNS = frozenset({
    'material_code','material_name','vehicle_model','local_abc','material_abc','material_type',
    'fleet_qty','vehicle_parc','on_hand_qty','in_transit_qty','on_order_qty',
    'net_supply_before_plan','open_order_net_qty','future_qty','lower','upper','avg_sales_3m','avg_sales_6m',
})


def review_order(row):
    result=row['result']
    priority=(9 if row.get('decision') else 0 if result['data_status']=='ERROR' or result['manual_flags']
              else 1 if result['quantity_status']=='ABOVE' else 2 if result['quantity_status']=='BELOW' else 3)
    return priority,row['input']['material_code']


def _review_order(items):
    return sorted(items, key=review_order)


def _pending_order(items):
    return _review_order(row for row in items if not (row.get('decision') or {}).get('status'))


def _reviewed_order(items):
    return _review_order(row for row in items if (row.get('decision') or {}).get('status'))


_REVIEW_ORDERS = {'all': _review_order, 'pending': _pending_order, 'reviewed': _reviewed_order}


def _draft_order(items):
    return sorted(items, key=lambda row: not row.get('return_requested'))


def _search_terms(items):
    return [(i['material_code']+' '+str(i.get('material_name') or '')).casefold()
            for i in map(effective_input, items)]


def query_items(items,q='',filter='all',column_filters=None,sort_key='',sort_direction='asc',reviewing=False,version_state=None,facets=None,*,snapshot=None,package=None):
    filters={key:({**rule,'values':{option_key(v,TYPES[key]) for v in rule['values']}} if 'values' in rule else rule)
             for key,rule in parse_filters(column_filters).items()}
    tag_rules = [(key, set(rule['tags']), rule.get('tag_match') == 'all')
                 for key, rule in filters.items() if 'tags' in rule]
    if sort_key and sort_key not in TYPES:raise HTTPException(422,'排序字段无效')
    if sort_direction not in ('asc','desc'):raise HTTPException(422,'排序方向无效')
    group,_,review_filter=filter.partition('/')
    purposes=set(group[4:].split(',')) if group.startswith('any:') else set()
    if not purposes<=PURPOSES:raise HTTPException(422,'组合筛选无效')
    if review_filter and review_filter not in ('pending','reviewed'):raise HTTPException(422,'复审进度筛选无效')
    search=q.casefold()
    fields=set(filters).union(facets or ())
    if sort_key:
        fields.add(sort_key)
    direct=fields<=_SOURCE_COLUMNS
    # A normal page turn needs neither merged inputs nor formatted spreadsheet cells.
    if not fields and not search and reviewing and filter in _REVIEW_ORDERS:
        build = _REVIEW_ORDERS[filter]
        return snapshot.project(build) if snapshot else build(items)
    if not fields and not search and filter=='all':
        if version_state=='DRAFT':return snapshot.project(_draft_order) if snapshot else _draft_order(items)
        return list(items)
    terms=snapshot.project(_search_terms) if search and snapshot else None
    need_input=bool((search and terms is None) or (direct and fields) or group=='unexplained' or group.startswith('abc:'))
    rows=[]
    present,missing=[],[]
    sort_numbers=bool(sort_key and TYPES[sort_key]=='number')
    for pos,row in enumerate(items):
        if terms is not None and search not in terms[pos]:continue
        r=row['result']
        if review_filter and bool(row.get('decision'))!=(review_filter=='reviewed'):continue
        i=effective_input(row) if need_input else None
        if search and terms is None and search not in (i['material_code']+' '+str(i.get('material_name') or '')).casefold():continue
        if purposes and purposes.isdisjoint(purpose_keys(row)):continue
        if group in ('delay','turnover','attention','pending','reviewed','returned','feedback','return_marked','rejected','WITHIN','BELOW','ABOVE','VERIFY','MANUAL','EXEMPT') and group not in review_group_keys(row):continue
        if group=='unexplained' and not submission_issues(i,r):continue
        if group=='air' and 'AIR' not in r['manual_flags']:continue
        if group=='modified' and not row.get('adjustment'):continue
        if group.startswith('abc:') and option_key(i.get('material_abc'),'enum')!=group[4:].casefold():continue
        if group=='ERROR' and r['data_status']!='ERROR':continue
        if group=='PENDING' and not r.get('basis_pending'):continue
        if not fields:
            rows.append(row)
            continue
        values={k:r.get(k,i.get(k)) for k in fields} if direct else display_row(row,version_state,package)
        # The system conclusion cell can show a primary decision and two warnings.
        # Selecting several displayed labels is a union, as for other checklists.
        status_labels=tuple(dict.fromkeys(v for v in (values['status'],r.get('turnover_warning'),'建议延迟补货' if r.get('delay_replenishment') else None) if v)) if 'status' in fields else ()
        failed=[key for key,rule in filters.items() if not matches_rule(status_labels if key=='status' else values.get(key), TYPES[key], rule)]
        if tag_rules and (not failed or (facets and len(failed) == 1)):
            # Compute the row labels once. Each column keeps its own AND/OR rule.
            tags = material_tags(row, package, source=i) or ('',)
            for key, selected_tags, require_all in tag_rules:
                if key in failed:
                    continue
                matched = selected_tags.issubset(tags) if require_all else not selected_tags.isdisjoint(tags)
                if not matched:
                    failed.append(key)
        if facets is not None and len(failed) <= 1:
            # Each dropdown reflects the other active conditions while allowing its own selection to be changed.
            for key in failed or facets:
                if key=='status' and key in facets:
                    facets[key].update(status_labels)
                elif key in facets:
                    raw=values.get(key)
                    facets[key].update(['' if raw is None else str(raw)])
        if failed:continue
        if sort_key:
            raw=values.get(sort_key)
            value=numeric(raw) if sort_numbers else str(raw).casefold() if raw is not None else None
            if value in (None,''):missing.append(row)
            else:present.append((value,row))
        else:rows.append(row)
    if sort_key:
        present.sort(key=lambda pair:pair[0],reverse=sort_direction=='desc')
        return [row for _,row in present]+missing
    elif purposes:
        pass  # Preserve input order across overlapping groups.
    elif reviewing:
        rows.sort(key=review_order)
    elif version_state=='DRAFT':
        rows.sort(key=lambda row:not row.get('return_requested'))
    return rows


def column_choices(items, key, search, tab, rules, version_state, *, package=None, tag_counts=None):
    if key not in TYPES:
        raise HTTPException(422,'筛选字段无效')
    counts = Counter()
    other_rules = {k:v for k,v in rules.items() if k!=key}
    if key in TAG_COLUMNS and tag_counts is not None:
        # Ignore only this column's filter. The other column can also filter by tags.
        candidates = query_items(items, search, tab, other_rules, version_state=version_state, package=package)
        for row in candidates:
            source = effective_input(row)
            value = row['result'].get(key, source.get(key))
            counts['' if value is None else str(value)] += 1
            tag_counts.update(material_tags(row, package, source=source) or ('',))
    elif not other_rules and not search and tab == 'all' and key in _SOURCE_COLUMNS:
        for item in items:
            value = item['result'].get(key, effective_input(item).get(key))
            counts['' if value is None else str(value)] += 1
    else:
        query_items(items,search,tab,other_rules,version_state=version_state,facets={key:counts},package=package)
    kind = TYPES[key]
    choices = {}
    for raw, count in counts.items():
        value = option_key(raw,kind)
        if value not in choices:
            choices[value] = {'value':value, 'label':str(raw).strip() if value else '', 'count':0}
        choices[value]['count'] += count
    return sorted(choices.values(),key=lambda opt:(opt['value']=='', numeric(opt['value']) if kind=='number' else opt['value']))
