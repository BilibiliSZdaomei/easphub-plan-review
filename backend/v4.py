"""V4-1211 rules shared by plan calculation, the review drawer and Excel exports."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MODEL = 'V4'
FIRST_REVISION = '2026-12-11'
REVISION = '2026-12-12'
THRESHOLDS = {'large_volume_cm3':250000, 'high_price_usd':200, 'medium_price_usd':100}
V4_NO_STOCK = ('侧围总成','大梁式车架')


def is_v4(package):
    return package.get('model') == MODEL and package.get('v4_revision') in (FIRST_REVISION, REVISION)


def minimum_stock(package):
    """Preserve the historical one-unit floor only on the original revision."""
    return 1 if package.get('v4_revision') == FIRST_REVISION else 0


def abc(item):
    grade = str(item.get('material_abc') or '').upper()
    return grade if grade in ('A','B','C','D') else str(item.get('local_abc') or '').upper()


def amount(value):
    try:
        number = Decimal(str(value))
        return number if number.is_finite() else None
    except (ValueError, InvalidOperation):
        return None


def label(price, volume, params):
    price, volume = amount(price), amount(volume)
    tags = []
    if price is not None:
        if price > Decimal(str(params['high_price_usd'])):
            tags.append('大金额')
        elif price >= Decimal(str(params['medium_price_usd'])):
            tags.append('中金额')
    if volume is not None and volume > Decimal(str(params['large_volume_cm3'])):
        tags.append('大体积')
    return '、'.join(tags)


def turnover_warning(stock, sales, params):
    # Match Excel's numeric division followed by a strict comparison.
    months=float(format(float(stock)/float(sales),'.15g'))
    if months < float(params['turnover_low_months']):
        return '周转过低'
    if months > float(params['turnover_high_months']):
        return '周转过高'
    return None


def recorded_trial(row):
    decision = row.get('decision')
    if not decision and row.get('return_requested') and not row.get('updated_return_trial'):
        decision = row.get('previous_decision')
    decision = decision or {}
    if 'adjusted_plan' in decision:
        return decision['adjusted_plan'],decision.get('adjusted_advice')
    return row['input'].get('trial_sea_qty'),row['result'].get('imported_trial_advice')


def adjusted_advice(item, result, adjusted, params):
    """AO replaces AA only. AF stays tied to the first assessment, AG is recomputed."""
    if adjusted in (None,'') or result.get('basis_pending'):
        return None
    sea = amount(adjusted)
    if sea is None or sea < 0:
        raise ValueError('调整后海运量须为非负数')
    stock = sum((amount(item.get(k)) or Decimal(0)) for k in ('on_hand_qty','open_order_net_qty','air_plan_qty')) + sea
    low, high = amount(result.get('lower')), amount(result.get('upper'))
    if result['data_status'] == 'ERROR':
        message = '计划数据异常，请核实'
    elif result['review_mode'] == 'EXEMPT':
        message = '小件免审核'
    elif result['review_mode'] == 'MANUAL':
        message = '用品精品，按市场需求人工判断'
    elif result['quantity_status'] == 'VERIFY':
        message = '没有装车量，建议核实后备货'
    elif low is None or high is None:
        message = '计划数据异常，请核实'
    elif stock < low:
        message = f'备货少，建议增加{(low-stock).quantize(Decimal(1),rounding=ROUND_HALF_UP):,f}pcs'
    elif stock > high:
        message = f'备货多，建议减少{(stock-high).quantize(Decimal(1),rounding=ROUND_HALF_UP):,f}pcs'
    else:
        message = '备货合理'
    if result.get('delay_replenishment'):
        message += '；建议延迟补货'
    sales = amount(result.get('m'))
    if result['review_mode'] != 'EXEMPT' and sales:
        warning=turnover_warning(stock,sales,params)
        if warning:
            message += '；'+warning+'预警'
    return message
