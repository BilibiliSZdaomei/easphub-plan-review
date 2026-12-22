"""Versioned replenishment rules shared by planning and review."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, ROUND_CEILING, ROUND_FLOOR, localcontext
from fractions import Fraction
import hashlib
import json
from .workbook_language import REASONS as WORKBOOK_REASON_LABELS
from .numbers import number, serial
from . import v4
from .governance import apply_governance, check_governance
from .material_words import description_matcher

PRECISION_VERSION = "UK0804-decimal-10-half-up-v1"
MODEL_V2 = "V2"
MODEL_V3 = "V3"
V3_REVISION = "2026-11-25"
V3_1130_REVISION = "2026-11-30"
V3_REQUIRED_SALES = {"current_sales": "T 当月销量", "shortage_qty": "U 缺货数量"}


def corrected_v3(package):
    return v4.is_v4(package) or (package.get("model") == MODEL_V3 and package.get("v3_revision") in (V3_REVISION, V3_1130_REVISION))


def is_v3_1130(package):
    return v4.is_v4(package) or (package.get("model") == MODEL_V3 and package.get("v3_revision") == V3_1130_REVISION)


def sales_input_errors(item):
    errors = []
    for key, label in V3_REQUIRED_SALES.items():
        try:
            raw = item.get(key)
            value = number(raw)
            if value is None or value < 0 or "%" in str(raw):
                raise ValueError
        except ValueError:
            errors.append({"field": key, "message": label + "必填，请填写非负数量，无则填 0"})
    return errors

REASON_LABELS = {
    "市场需求变化": "预计用量有变化",
    "已确认特殊订单": "已有订单要交付",
    "补货节奏": "配合船期或到货时间",
    "特殊物料": "备件有特殊备货要求",
    "数据口径说明": "库存或销量需要说明",
    "其他": "其他原因",
}
REASON_CODES = {label: code for code, label in REASON_LABELS.items()}
REASON_CODES.update({en: REASON_CODES[zh] for en, zh in WORKBOOK_REASON_LABELS.items()})


def canonical_reason(value):
    return REASON_CODES.get(value, value) if isinstance(value, str) else value


DELAY_DEFAULTS = {
    "delay_on_hand_months": 4, "delay_net_months": 9,
    "delay_vehicle_parc": 10000, "small_delay_qty": 150,
}
TURNOVER_DEFAULTS = {"turnover_low_months": 3, "turnover_high_months": 9}
DEFAULTS = {
    "fixed_ab": 12, "fixed_non_ab": 3, "fleet_low_threshold": 1000,
    "target_ratio_threshold": 1.5, "upper_months_key": 15, "upper_months_non_key": 12,
    "dangerous_fleet_threshold": 10000, "dangerous_ratio": 0.0015, "dangerous_fixed": 10,
    "maintenance_fixed": 200, "maintenance_fleet_low_ratio": 0.5,
    "maintenance_fleet_high_ratio": 0.6, "maintenance_lower_months": 12,
    "maintenance_upper_months": 24, "small_display_upper": 10000,
}
KEYWORDS = {
    "small": "螺栓 螺母 卡扣 螺钉 垫圈 堵盖 字标 垫片 管夹 缓冲块 子母扣 密封圈 限位块 整车标贴 螺帽".split(),
    "maintenance": "滤 刮片 制动片 制动盘 火花塞 油 液 保养件 Maintenance".split(),
    "dangerous": "补胎液 冷却液 电池 胶 气雾 喷剂 防冻 清洗剂 制冷剂".split(),
    "manual": "工具 工装 服装 文创 套装 底护板 诊断 脚垫 后备箱垫 行李箱衬垫 装置 充电盒 充电桩 小行程件 标定 车模 工作服 头枕 腰靠 麦克 保养手册".split(),
    "no_stock": ["子午线轮胎"],
}
KEYWORDS_1130 = {
    "maintenance": "滤清器 滤芯 过滤器 灰滤 放油螺塞 刮片 制动片 制动盘 火花塞 制动液 冷却液 防冻液 齿轮油 发动机油 减震油 保养件 Maintenance".split(),
    "dangerous": "补胎液 冷却液 电池 油液 气囊 安全带 防冻液 清洗剂 制冷剂".split(),
    "manual": (
        "文创 工作服 服装 工装 汽修综合工具 工具箱总成 套装 VI标识 车模 帽子 露营 杯子 马克杯 充电桩 充电枪 充电盒 背包 手板件 头枕 "
        "伞_ 铭牌_ 行李网兜 宣传看板 挎包 丝巾 钥匙包 胸针 笔记本 脚垫 后备箱垫 行李箱衬垫 轮外挡泥板 底护板 麦克 行李架 拖车钩 "
        "车顶行李箱 行李框 遮物帘 爬梯 滑雪板架 自行车架 防滚架 卷帘盖 货箱顶盖 电动踏板 二级踏板 储物盒衬垫 腰靠 拉杆箱 围巾 太阳镜 "
        "加湿器 抱枕 盘子 诊断 标识标贴 手提袋 钥匙扣 明信片 领带 防护类 胸牌 香膏 保养手册 标定 小行程件 装置 电动尾门系统"
    ).split(),
}
PARAM_LABELS = {
    "fixed_ab": "A/B 类固定比较值", "fixed_non_ab": "其他分类固定比较值",
    "fleet_low_threshold": "低装车量阈值", "target_ratio_threshold": "目标库存倍数阈值",
    "upper_months_key": "重点车型上限月数", "upper_months_non_key": "非重点上限月数",
    "dangerous_fleet_threshold": "危包常规装车量阈值", "dangerous_ratio": "危包装车量比例",
    "dangerous_fixed": "危包固定比较值", "maintenance_fixed": "保养件固定比较值",
    "maintenance_fleet_low_ratio": "保养件备用装车量比例", "maintenance_fleet_high_ratio": "保养件常规装车量比例",
    "maintenance_lower_months": "保养件下限月数", "maintenance_upper_months": "保养件上限月数",
    "small_display_upper": "小件参考上限（免数量审核）",
    "delay_on_hand_months": "延迟补货 · 在库月数", "delay_net_months": "延迟补货 · 净库存月数",
    "delay_vehicle_parc": "延迟补货 · 最低备件保有量", "small_delay_qty": "小件延迟补货 · 最低净库存",
    "turnover_low_months": "周转过低（月）", "turnover_high_months": "周转过高（月）",
    "sales_trend_ratio":"销量趋势大幅变化比例（0.5 表示 50%）",
    "large_volume_cm3":"大体积阈值（cm³）","high_price_usd":"大金额阈值（USD）","medium_price_usd":"中金额起点（USD）",
}
FLAG_LABELS = {"AIR": "空运必要性待确认", "COLLISION": "特殊分类重叠", "MISSING_RATE": "缺更换率且目标为零",
               "NO_SEA_RANGE": "仅调整海运无法达标", "ABC_MISSING": "物料分类缺失", "MANUAL": "按市场需求人工判断",
               "NO_FLEET": "没有装车量，建议核实后备货"}

def default_package(model=MODEL_V2):
    package = {"params": deepcopy(DEFAULTS), "keywords": deepcopy(KEYWORDS), "overrides": {}, "precision_version": PRECISION_VERSION}
    if model == v4.MODEL:
        return upgrade_to_v4(package)
    if model == MODEL_V3:
        return upgrade_to_v3(package)
    return upgrade_to_v2(package) if model == MODEL_V2 else package

def upgrade_to_v2(package):
    updated = deepcopy(package)
    updated["model"] = MODEL_V2
    updated["params"] = {**DELAY_DEFAULTS, **updated["params"]}
    return updated

def upgrade_to_v3(package):
    updated = upgrade_to_v2(package)
    updated["model"] = MODEL_V3
    updated["v3_revision"] = V3_1130_REVISION if is_v3_1130(package) else V3_REVISION
    updated["params"] = {**TURNOVER_DEFAULTS, **updated["params"]}
    return updated


def upgrade_to_v3_1130(package):
    updated = upgrade_to_v3(package)
    if is_v3_1130(updated):
        return updated
    updated["v3_revision"] = V3_1130_REVISION
    if Decimal(str(updated["params"]["dangerous_fixed"])) == DEFAULTS["dangerous_fixed"]:
        updated["params"]["dangerous_fixed"] = 6
    for group, standard_words in KEYWORDS_1130.items():
        # Carry deliberate warehouse additions and exclusions into the editable revision.
        current = updated["keywords"][group]
        removed = set(KEYWORDS[group]).difference(current)
        custom = [word for word in current if word not in KEYWORDS[group]]
        updated["keywords"][group] = list(dict.fromkeys([word for word in standard_words if word not in removed] + custom))
    return updated

def upgrade_to_v4(package):
    from .v4_sources import BASELINE_SOURCE, SOURCE_1217
    if v4.is_v4(package):
        updated = deepcopy(package)
        if updated["v4_source"] == BASELINE_SOURCE:
            updated["v4_source"] = SOURCE_1217
    else:
        updated = upgrade_to_v3_1130(package)
        updated.update(model=v4.MODEL, v4_source=SOURCE_1217)
        updated["params"].update(v4.THRESHOLDS)
        updated["keywords"]["no_stock"] = list(dict.fromkeys([*updated["keywords"]["no_stock"],*v4.V4_NO_STOCK]))
    updated["v4_revision"] = v4.REVISION
    updated["params"].setdefault(v4.TREND_RATIO, v4.TREND_DEFAULT)
    return updated


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def uk_round(n):
    # Normalize Excel's serialized input tails at a single versioned boundary.
    return n.quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP).quantize(Decimal(1), rounding=ROUND_HALF_UP)

def validate_package(package):
    if not isinstance(package, dict):
        return ["规则参数格式有误"]
    errors = []
    if set(package) - {"params", "keywords", "overrides", "model", "precision_version", "master_data", "target_policy", "v3_revision", "v4_revision", "v4_source"}:
        errors.append("含有不支持的规则字段")
    if "v3_revision" in package and not corrected_v3(package):
        errors.append("V3 修订版本无效")
    if package.get("precision_version") != PRECISION_VERSION:
        errors.append("精度策略必须使用受支持的版本")
    model = package.get("model", "0804")
    if model == v4.MODEL or "v4_revision" in package or "v4_source" in package:
        import re
        if not v4.is_v4(package) or not re.fullmatch(r"[0-9a-f]{64}", str(package.get("v4_source",""))):
            errors.append("V4 修订版本或数据源无效")
    if model not in ("0804", MODEL_V2, MODEL_V3, v4.MODEL):
        errors.append("审核规则版本无效")
    params = package.get("params")
    keywords = package.get("keywords")
    overrides = package.get("overrides", {})
    if not all(isinstance(section, dict) for section in (params, keywords, overrides)):
        return errors + ["参数、关键词和物料类型覆盖必须按字段填写"]
    keys = list(DEFAULTS)
    if model in (MODEL_V2, MODEL_V3, v4.MODEL):
        keys.extend(DELAY_DEFAULTS)
    if model in (MODEL_V3, v4.MODEL):
        keys.extend(TURNOVER_DEFAULTS)
    if model == v4.MODEL:
        keys.extend(v4.THRESHOLDS)
        if v4.has_indicators(package):
            keys.append(v4.TREND_RATIO)
    if set(params).difference(keys):
        errors.append("含有所选模型不支持的参数")
    if set(keywords).difference(KEYWORDS):
        errors.append("含有不支持的物料关键词分类")
    for key in keys:
        try:
            n = Decimal(str(params.get(key)))
            if not n.is_finite():
                errors.append(f"{PARAM_LABELS[key]}不是有效数字")
            elif n <= 0:
                errors.append(f"{PARAM_LABELS[key]}必须大于零")
            elif ("ratio" in key and key != "target_ratio_threshold" and n > 1) or n > 1000000:
                errors.append(f"{PARAM_LABELS[key]}超出范围")
        except (InvalidOperation, ValueError):
            errors.append(f"{PARAM_LABELS[key]}不是有效数字")
    if v4.is_v4(package) and not errors and Decimal(str(params["medium_price_usd"])) > Decimal(str(params["high_price_usd"])):
        errors.append("中金额起点不能高于大金额阈值")
    if model in (MODEL_V3,v4.MODEL) and not errors and Decimal(str(params["turnover_low_months"])) >= Decimal(str(params["turnover_high_months"])):
        errors.append("周转过低月数必须小于过高月数")
    for group in KEYWORDS:
        words = keywords.get(group)
        if is_v3_1130(package) and group in ("maintenance", "manual"):
            # Two source sheets may contribute 10,000 rows each, plus existing rule exceptions.
            if not isinstance(words, list) or len(words) > 20100:
                errors.append(f"{group}分类数据超过支持的清单容量")
            elif any(not isinstance(w, str) or not w.strip() or len(w) > 32767 for w in words):
                errors.append(f"{group}包含无效的分类描述")
        elif not isinstance(words, list) or not words or len(words) > 100:
            errors.append(f"{group}需要1至100个关键词")
        elif any(not isinstance(w, str) or not w.strip() or len(w) > 80 for w in words):
            errors.append(f"{group}包含空白或过长关键词")
    for code, group in overrides.items():
        if not isinstance(code, str) or not code.strip() or group not in (*KEYWORDS, "normal"):
            errors.append("物料类型覆盖无效")
    return errors + check_governance(package)

def turnover_sales_basis(item, fields, average):
    """Keep 1 sale / 3 months exact when comparing cover to the policy thresholds."""
    months = item.get("monthly_sales") or {}
    labels = item.get("month_labels") or []
    if average and len(labels) == 6 and isinstance(months, dict):
        for key, window in (("avg_sales_3m", labels[-3:]), ("avg_sales_6m", labels)):
            if fields[key] != average:
                continue
            try:
                values = [number(months.get(label)) for label in window]
            except ValueError:
                continue
            present = [v for v in values if v is not None]
            if present and sum(present) / len(present) == average:
                if all(v==v.to_integral_value() for v in present):
                    return Fraction(sum(map(int,present))), len(present)
                return sum(map(Fraction, present)), len(present)
    return Fraction(average or 0), 1


def turnover_and_delay(fields, m, future, small, maintenance, params, v3=False, sales_basis=None):
    stock = fields["on_hand_qty"]
    net = fields["open_order_net_qty"] if "open_order_net_qty" in fields else fields["net_supply_before_plan"]
    parc = fields["vehicle_parc"]
    if v3 and parc is None:
        parc = fields["fleet_qty"]
    six_months = fields["avg_sales_6m"]
    def months(qty):
        return qty / m if qty is not None and m and m > 0 else None
    def relative_to_limit(qty, limit):
        if sales_basis is not None:
            total, count = sales_basis
            # Compare exact rational quantities without constructing and reducing
            # intermediate fractions on each of the four policy boundaries.
            q_num, q_den = qty.as_integer_ratio()
            l_num, l_den = limit.as_integer_ratio()
            value = q_num * count * total.denominator * l_den
            bound = total.numerator * l_num * q_den
        else:
            with localcontext() as precision:
                precision.prec = max(precision.prec, 36)
                value, bound = qty, round(m * limit, 10)
        return (value > bound) - (value < bound)
    on_hand, pipeline, after = (months(qty) for qty in (stock, net, future))
    if small:
        delay = None if net is None or six_months is None else net >= params["small_delay_qty"] and six_months == 0
    elif maintenance or parc is None or parc < params["delay_vehicle_parc"] or m == 0:
        delay = False
    elif on_hand is None or pipeline is None:
        delay = None
    else:
        delay = (relative_to_limit(stock, params["delay_on_hand_months"]) > 0
                 and relative_to_limit(net, params["delay_net_months"]) > 0)
    timing = {"on_hand_months": serial(on_hand), "pipeline_days": serial(pipeline * 30) if pipeline is not None else None,
              "future_days": serial(after * 30) if after is not None else None, "delay_replenishment": delay}
    if v3:
        warning = None
        if not small and after is not None:
            if relative_to_limit(future, params["turnover_low_months"]) < 0:
                warning = "周转过低"
            elif relative_to_limit(future, params["turnover_high_months"]) > 0:
                warning = "周转过高"
        timing["turnover_warning"] = warning
    return timing

def quantity_advice(mode, status, gap, unit, delay):
    if status == "UNAVAILABLE":
        advice = "计划数据异常，请核实"
    elif mode == "EXEMPT":
        advice = "小件免审核"
    elif mode == "MANUAL":
        advice = "用品精品，按市场需求人工判断"
    elif status == "VERIFY":
        advice = FLAG_LABELS["NO_FLEET"]
    elif status in ("ABOVE", "BELOW"):
        suffix = "pcs" if unit in ("PCS", "EA") else unit
        amount = serial(gap)
        whole, point, fraction = amount.partition(".")
        amount = f"{int(whole):,}{point}{fraction}"
        action = "备货多，建议减少" if status == "ABOVE" else "备货少，建议增加"
        advice = f"{action}{amount}{suffix}"
    else:
        advice = "备货合理"
    return advice + ("；建议延迟补货" if delay else "")

def v4_fields(item,package,lookup):
    if lookup is None:
        from .v4_sources import local_basis
        lookup = local_basis(item)
    indicators = {}
    if v4.has_indicators(package):
        indicators['sales_trend'] = v4.sales_trend(item.get('avg_sales_3m'), item.get('avg_sales_6m'),
                                                  package['params'][v4.TREND_RATIO])
        indicators['air_allowed'] = lookup.get('air_allowed') or '无数据'
    return {**indicators,'v4_basis':lookup,'large_value_flag':v4.label(lookup['fob_usd'],lookup['unit_cm3'],package['params']),
            'audit_abc':v4.abc(item),'v4_revision':package['v4_revision']}


def pending_plan_result(item):
    """Record the plan inputs without running any inventory rule."""
    errors, flags = [], []
    for key, label in (('sea_plan_qty', '海运计划'), ('air_plan_qty', '空运计划')):
        try:
            if any(mark in str(item.get(key)) for mark in ("%", "％")):
                raise ValueError("请填写数量，不能填写百分比")
            qty = number(item.get(key))
            if qty is None or qty < 0:
                errors.append({'field': key, 'message': label + '应填写非负数'})
            elif key == 'air_plan_qty' and qty > 0:
                flags.append('AIR')
        except ValueError as exc:
            errors.append({'field': key, 'message': label + '：' + str(exc)})
    message = '待补本行基础数据，需人工复审'
    return {
        'basis_pending': True, 'data_status': 'ERROR' if errors else 'PENDING',
        'review_mode': 'MANUAL', 'quantity_status': 'UNAVAILABLE', 'rule_id': '',
        'lower_raw': None, 'upper_raw': None, 'lower': None, 'upper': None,
        'future_qty': None, 'quantity_gap': None, 'sea_feasible': None,
        'sea_lower': None, 'sea_upper': None, 'suggested_sea_qty': None,
        'residual_excess': None, 'm': None, 'on_hand_months': None,
        'pipeline_days': None, 'future_days': None, 'delay_replenishment': None,
        'manual_flags': flags, 'errors': errors, 'warnings': [message],
        'matched_keywords': {}, 'override': None, 'advice': '需人工复审',
        'explanation': message, 'precision_version': PRECISION_VERSION,
        'input_hash': fingerprint(item),
    }


def match_material_type(item, package):
    description = str(item.get("material_name") or "") + str(item.get("material_type") or "")
    hits = {}
    for group, words in package["keywords"].items():
        source = description + (str(item.get("material_abc") or "") if group == "maintenance" else "")
        if is_v3_1130(package):
            hits[group] = description_matcher(words)(source)
        else:
            folded = source.casefold()
            hits[group] = [word for word in words if word.casefold() in folded]
    return hits, package.get("overrides", {}).get(str(item.get("material_code")))


def calculate(item, package=None, *, lookup=None):
    package = package or default_package()
    item, master_basis = apply_governance(item, package)
    current_v4 = v4.is_v4(package)
    v3 = package.get("model") in (MODEL_V3,v4.MODEL)
    november_30 = is_v3_1130(package)
    v2 = v3 or package.get("model") == MODEL_V2
    p = {k: Decimal(str(v)) for k, v in package["params"].items()}
    errors, flags, warnings = [], [], []
    fields = {}
    supply_field = "open_order_net_qty" if november_30 else "net_supply_before_plan"
    numeric_fields = ("fleet_qty", "avg_sales_3m", "avg_sales_6m", "replacement_rate", "replacement_target", "sales_target",
                      supply_field, "sea_plan_qty", "air_plan_qty", "quantity_step")
    labels = {"fleet_qty": "装车量", "avg_sales_3m": "三个月月均销量", "avg_sales_6m": "六个月月均销量",
              "replacement_rate": "稳态更换率", "replacement_target": "更换率目标", "sales_target": "销量目标",
              "net_supply_before_plan": "审核前净额", "open_order_net_qty": "未清（在途+在订-缺货）",
              "sea_plan_qty": "海运计划", "air_plan_qty": "空运计划", "quantity_step": "订货步长"}
    if v2:
        numeric_fields += ("on_hand_qty", "vehicle_parc")
        labels.update(on_hand_qty="在库数量", vehicle_parc="备件保有量")
    for key in numeric_fields:
        try:
            if (key in ("sea_plan_qty", "air_plan_qty") or (november_30 and key == supply_field)) and any(
                mark in str(item.get(key, "")) for mark in ("%", "％")
            ):
                raise ValueError("请填写数量，不能填写百分比")
            fields[key] = number(item.get(key, 1 if key == "quantity_step" else None))
            if fields[key] is not None and key != supply_field and fields[key] < 0:
                errors.append({"field": key, "message": labels[key] + "不能为负数"})
        except ValueError as e:
            fields[key] = None
            errors.append({"field": key, "message": labels[key] + "：" + str(e)})
    def require(*keys):
        for key in keys:
            if fields[key] is None and not any(e["field"] == key for e in errors):
                errors.append({"field": key, "message": labels[key] + "缺失，请补齐来源数据"})
    if not str(item.get("material_code") or "").strip():
        errors.append({"field": "material_code", "message": "物料号不能为空"})
    if not str(item.get("material_name") or "").strip() and not str(item.get("material_type") or "").strip():
        errors.append({"field": "material_name", "message": "缺少物料名称或类型，无法识别分类"})
    if november_30:
        # Excel uses zero for empty input cells in these arithmetic comparisons. W has
        # that meaning only on the new form; a historical net value does not supply W.
        for key in ("fleet_qty", "avg_sales_3m", "avg_sales_6m", "on_hand_qty"):
            if item.get(key) in (None, ""):
                fields[key] = Decimal(0)
        if item.get("source_schema") in v4.OPEN_SCHEMAS and item.get(supply_field) in (None, ""):
            fields[supply_field] = Decimal(0)
    require(supply_field, "sea_plan_qty", "air_plan_qty", "quantity_step")
    if corrected_v3(package):
        errors.extend(sales_input_errors(item))
    elif v3:
        require("on_hand_qty")
    if item.get('uom','PCS') not in ('PCS','EA','SET','L','KG','M'):
        errors.append({'field':'uom','message':'计量单位不在标准合同内，请统一为PCS/EA、SET、L、KG或M并确认数量换算'})
    if fields["quantity_step"] is not None and fields["quantity_step"] <= 0:
        errors.append({"field": "quantity_step", "message": "订货步长必须大于零"})
    if fields["replacement_rate"] is not None and fields["replacement_rate"] > 1:
        errors.append({"field": "replacement_rate", "message": "更换率应以小数或百分号提供，例如0.0015或0.15%"})
    for key in ("sea_plan_qty", "air_plan_qty"):
        if fields[key] is not None and fields["quantity_step"] and fields["quantity_step"] > 0 and fields[key] % fields["quantity_step"]:
            errors.append({"field": key, "message": labels[key] + "不符合订货步长"})
    hits, override = match_material_type(item, package)
    is_type = lambda key: override == key if override else bool(hits[key])
    small, manual, maintenance, dangerous, no_stock = (is_type(k) for k in ("small", "manual", "maintenance", "dangerous", "no_stock"))
    mode = "EXEMPT" if small else "MANUAL" if manual else "AUTO"
    if hits["dangerous"] and (hits["maintenance"] or hits["small"] or hits["manual"]):
        flags.append("COLLISION")
    if fields["air_plan_qty"] is not None and fields["air_plan_qty"] > 0:
        flags.append("AIR")
    if manual and not small:
        flags.append("MANUAL")
    g, x, y, w = (fields[k] for k in ("fleet_qty", "replacement_target", "sales_target", "replacement_rate"))
    verify_fleet = november_30 and g == 0 and not fields["vehicle_parc"] and mode == "AUTO"
    a, b = fields["avg_sales_3m"], fields["avg_sales_6m"]
    m = max(a, b) if a is not None and b is not None else None
    grade = v4.abc(item) if current_v4 else item.get("material_abc")
    fixed = p["fixed_ab"] if grade in ("A", "B") else p["fixed_non_ab"]
    lower = upper = None
    rule_id, explanation = "", ""
    if small:
        lower, upper, rule_id = Decimal(0), p["small_display_upper"], "UK-R01"
        explanation = "小件免数量审核，参考上限不作为拦截条件。"
    elif no_stock:
        lower, upper, rule_id = Decimal(0), Decimal(0), "UK-R02"
        explanation = "命中不备货清单，库存上下限均为 0。" if current_v4 else "子午线轮胎按本标准不备货。" if v2 else "子午线轮胎采用英国默认不备货规则。"
    elif (manual or verify_fleet) and (g is None or m is None or x is None or y is None):
        explanation = FLAG_LABELS["NO_FLEET"] if verify_fleet else "用品精品按实际市场需求由审核人判断。"
    elif maintenance:
        require("fleet_qty", "avg_sales_3m", "avg_sales_6m")
        if g is not None and m is not None:
            if g < p["fleet_low_threshold"] or m == 0:
                lower, upper = sorted((p["maintenance_fixed"], g * p["maintenance_fleet_low_ratio"]))
                rule_id, explanation = "UK-R03", "保养件低装车量或无销量，比较固定值与装车量比例。"
            else:
                lower, upper = m * p["maintenance_lower_months"], max(m * p["maintenance_upper_months"], g * p["maintenance_fleet_high_ratio"])
                rule_id, explanation = "UK-R04", "保养件按月均销量与装车量计算储备区间。"
    elif dangerous and (g is None or not (g > p["dangerous_fleet_threshold"] and w is not None and w > 0)):
        require("fleet_qty")
        if g is not None:
            lower, upper = sorted((g * p["dangerous_ratio"], p["dangerous_fixed"]))
            rule_id, explanation = "UK-R05", "危包未达到常规分支条件，比较装车量比例与固定值。"
    else:
        require("avg_sales_3m", "avg_sales_6m", "replacement_target")
        if not grade:
            flags.append("ABC_MISSING")
            warnings.append("分类缺失，固定值仅作参考" if v2 else "分类缺失，固定值仅作为英国参考结果")
        if m == 0:
            require("fleet_qty")
            if g is not None and x is not None:
                lower, upper = (fixed if g < p["fleet_low_threshold"] else min(x, fixed)), max(x, fixed)
                rule_id = "UK-R06" if g < p["fleet_low_threshold"] else "UK-R07"
                explanation = "无销量，比较更换率目标与分类固定值；低装车量采用固定下限。"
        elif m is not None:
            require("sales_target")
            if x is not None and y is not None:
                lower = min(x, y)
                ratio_high = max(x, y) > p["target_ratio_threshold"] * lower if v2 else x > p["target_ratio_threshold"] * y
                if ratio_high:
                    key = item.get("is_key_model")
                    if not isinstance(key, bool):
                        errors.append({"field": "is_key_model", "message": "该分支需要明确是否为重点车型"})
                    upper = m * p["upper_months_key" if key is True else "upper_months_non_key"]
                    rule_id, explanation = "UK-R08", "更换率目标大于销量目标的倍数阈值，上限按重点车型储备月数计算。"
                    if v2:
                        upper = max(upper, lower)
                        explanation = "两目标差距超过倍数阈值，取储备周期数量和下限中的较大值作为上限。"
                else:
                    upper = max(x, y)
                    rule_id, explanation = "UK-R09", "销量目标优先或两目标差距未超过阈值，取较小值为下限、较大值为上限。"
                    if v2:
                        explanation = "两目标在倍数阈值内，取小值为下限、大值为上限。"
                if (w is None or w == 0) and x == 0:
                    flags.append("MISSING_RATE")
    raw_l, raw_u = lower, upper
    if lower is not None and upper is not None:
        lower, upper = uk_round(lower), uk_round(upper)
        if current_v4:
            lower = Decimal(0) if no_stock else max(Decimal(v4.minimum_stock(package)), lower)
        elif lower > upper:
            errors.append({"field": "rule", "message": "库存下限高于上限，请由规则负责人检查参数"})
    t, sea, air = (fields[k] for k in (supply_field, "sea_plan_qty", "air_plan_qty"))
    additional_supply = fields["on_hand_qty"] if v3 and not corrected_v3(package) else air
    base_supply = t + additional_supply if t is not None and additional_supply is not None else None
    if november_30 and base_supply is not None:
        base_supply = base_supply + fields["on_hand_qty"] if fields["on_hand_qty"] is not None else None
    future = base_supply + sea if base_supply is not None and sea is not None else None
    status, gap, feasible, sea_l, sea_u, suggested, residual = "UNAVAILABLE", None, None, None, None, None, None
    if not errors:
        if mode != "AUTO":
            status = "NOT_APPLICABLE"
        elif verify_fleet:
            status = "VERIFY"
            flags.append("NO_FLEET")
        elif lower is not None and upper is not None and future is not None:
            status = "BELOW" if future < lower else "ABOVE" if future > upper else "WITHIN"
            gap = lower-future if status == "BELOW" else future-upper if status == "ABOVE" else Decimal(0)
            step = fields["quantity_step"]
            lo = (max(Decimal(0), lower-base_supply)/step).to_integral_value(rounding=ROUND_CEILING)*step
            hi = ((upper-base_supply)/step).to_integral_value(rounding=ROUND_FLOOR)*step
            feasible = hi >= lo
            if feasible:
                sea_l, sea_u = lo, hi
                suggested = min(max(sea, lo), hi)
                residual = Decimal(0)
            else:
                suggested, residual = Decimal(0), max(Decimal(0), base_supply-upper)
                flags.append("NO_SEA_RANGE")
    timing = {}
    if v2:
        sales_basis = turnover_sales_basis(item, fields, m) if november_30 else None
        timing = turnover_and_delay(fields, m, future, small, maintenance, p, v3, sales_basis)
        if current_v4 and not small and m and future is not None:
            timing['turnover_warning']=v4.turnover_warning(future,m,p)
        timing["advice"] = quantity_advice(mode, status, gap, item.get("uom") or "PCS", timing["delay_replenishment"])
        if timing.get("turnover_warning"):
            timing["advice"] += "；" + timing["turnover_warning"] + "预警"
    if current_v4:
        timing.update(v4_fields(item,package,lookup))
    return {
        **timing,
        **({'v3_revision': package['v3_revision']} if corrected_v3(package) else {}),
        **({'master_basis': master_basis} if master_basis else {}),
        "data_status": "ERROR" if errors else "WARNING" if warnings or "MISSING_RATE" in flags or status == "VERIFY" else "VALID",
        "review_mode": mode, "quantity_status": status, "rule_id": rule_id,
        "lower_raw": serial(raw_l), "upper_raw": serial(raw_u), "lower": serial(lower), "upper": serial(upper),
        "future_qty": serial(future), "quantity_gap": serial(gap), "sea_feasible": feasible,
        "sea_lower": serial(sea_l), "sea_upper": serial(sea_u), "suggested_sea_qty": serial(suggested),
        "residual_excess": serial(residual), "manual_flags": list(dict.fromkeys(flags)),
        "matched_keywords": hits, "override": override, "errors": errors, "warnings": warnings,
        "explanation": explanation, "m": serial(m), "precision_version": PRECISION_VERSION,
        "input_hash": fingerprint(item),
    }

def submission_issues(item, result):
    issues = list(result["errors"])
    reason = str(item.get("reason") or "").strip()
    risk_flags = [f for f in result["manual_flags"] if f != "AIR"]
    if (result["quantity_status"] in ("BELOW", "ABOVE") or (result["review_mode"] == "MANUAL" and not result.get('basis_pending')) or risk_flags) and not reason:
        issues.append({"field": "reason", "message": "请说明保留当前计划的原因或需求依据"})
    if reason and not item.get("reason_code"):
        issues.append({"field": "reason_code", "message": "请选择原因类别"})
    if "AIR" in result["manual_flags"] and not str(item.get("air_reason") or "").strip():
        issues.append({"field": "air_reason", "message": "请说明本次空运的必要性"})
    return issues
