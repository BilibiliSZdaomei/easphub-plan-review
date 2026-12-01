from copy import deepcopy

import pytest

from backend.adapters import v2_sales
from backend.rules import (
    MODEL_V3, V3_1130_REVISION, V3_REVISION, calculate, corrected_v3, default_package,
    is_v3_1130, upgrade_to_v3, upgrade_to_v3_1130, validate_package,
)
from test_rules import row


def plan(**overrides):
    return row(**{'on_hand_qty': 67, 'open_order_net_qty': 100, 'sea_plan_qty': 50,
                  'air_plan_qty': 0, 'current_sales': 0, 'shortage_qty': 5,
                  'vehicle_parc': 12000, 'source_schema': 'V3-1130', **overrides})


def test_published_revisions_are_distinct_and_warehouse_changes_survive_upgrade():
    old = default_package(MODEL_V3)
    old['keywords']['manual'].append('地方专用')
    old['keywords']['manual'].remove('工作服')
    old['params']['fixed_ab'] = 8
    old['overrides']['SKU1'] = 'normal'
    saved = deepcopy(old)
    new = upgrade_to_v3_1130(old)
    assert old == saved and old['v3_revision'] == V3_REVISION
    assert is_v3_1130(new) and corrected_v3(new) and corrected_v3(old) and not is_v3_1130(old)
    assert new['params']['dangerous_fixed'] == 6 and new['params']['fixed_ab'] == 8
    assert '工作服' not in new['keywords']['manual'] and '地方专用' in new['keywords']['manual']
    assert '汽修综合工具' in new['keywords']['manual'] and '工具' not in new['keywords']['manual']
    assert new['overrides'] == {'SKU1': 'normal'}
    new['params']['dangerous_fixed'] = 5
    assert upgrade_to_v3(new) == new and upgrade_to_v3_1130(new) == new and not validate_package(new)


def test_1130_inventory_and_sea_range_never_reuse_the_old_net_or_deduct_shortage_twice():
    pkg = upgrade_to_v3_1130(default_package(MODEL_V3))
    result = calculate(plan(net_supply_before_plan=9999), pkg)
    assert result['future_qty'] == '217' and result['v3_revision'] == V3_1130_REVISION
    short = calculate(plan(open_order_net_qty=-30, air_plan_qty=20), pkg)
    assert not short['errors'] and short['future_qty'] == '107'
    assert (short['sea_lower'], short['sea_upper']) == ('23', '43')
    old_row = plan(source_schema=None)
    del old_row['open_order_net_qty']
    missing = calculate(old_row, pkg)
    assert missing['future_qty'] is None and [e['field'] for e in missing['errors']] == ['open_order_net_qty']
    assert calculate(plan(on_hand_qty=None, open_order_net_qty=None), pkg)['future_qty'] == '50'
    assert calculate(plan(open_order_net_qty='20%'), pkg)['errors'][0]['field'] == 'open_order_net_qty'


@pytest.mark.parametrize('name,status,mode', [
    ('螺钉', 'NOT_APPLICABLE', 'EXEMPT'),
    ('工具箱总成', 'NOT_APPLICABLE', 'MANUAL'),
    ('发动机油', 'VERIFY', 'AUTO'),
    ('燃油泵', 'VERIFY', 'AUTO'),
])
def test_dual_missing_fleet_follows_special_material_priority(name, status, mode):
    pkg = upgrade_to_v3_1130(default_package(MODEL_V3))
    r = calculate(plan(material_name=name, fleet_qty=None, vehicle_parc=0), pkg)
    assert not r['errors'] and (r['quantity_status'], r['review_mode']) == (status, mode)
    assert bool(r['matched_keywords']['maintenance']) == (name == '发动机油')
    assert ('NO_FLEET' in r['manual_flags']) == (status == 'VERIFY')
    if status == 'VERIFY':
        assert r['data_status'] == 'WARNING' and r['advice'].startswith('没有装车量，建议核实后备货')


def test_delay_uses_open_orders_and_cover_uses_stock_plus_open_orders_and_plans():
    pkg = upgrade_to_v3_1130(default_package(MODEL_V3))
    sparse = plan(avg_sales_3m=1, avg_sales_6m=1, on_hand_qty=11, open_order_net_qty=0,
                  sea_plan_qty=0)
    assert calculate(sparse, pkg)['delay_replenishment'] is False
    assert calculate(sparse, pkg)['turnover_warning'] == '周转过高'
    assert calculate({**sparse, 'open_order_net_qty': 10}, pkg)['delay_replenishment'] is True
    small = {**sparse, 'material_name': '螺栓', 'on_hand_qty': 151, 'avg_sales_6m': 0}
    assert calculate(small, pkg)['delay_replenishment'] is False
    assert calculate({**small, 'open_order_net_qty': 150}, pkg)['delay_replenishment'] is True


def test_strict_turnover_limits_use_exact_observed_sales_without_hiding_nearby_crossings():
    monthly = [0, 0, 0, 0, 0, 1]
    labels = list('ABCDEF')
    pkg = upgrade_to_v3_1130(default_package(MODEL_V3))
    source = plan(month_labels=labels, monthly_sales=dict(zip(labels, monthly)),
                  avg_sales_3m=v2_sales(monthly[-3:]), avg_sales_6m=v2_sales(monthly),
                  on_hand_qty=0, open_order_net_qty=0, sea_plan_qty=3)
    assert calculate(source, pkg)['turnover_warning'] is None
    assert calculate({**source, 'open_order_net_qty': '0.000000000001'}, pkg)['turnover_warning'] == '周转过高'
    assert calculate({**source, 'sea_plan_qty': 1}, pkg)['turnover_warning'] is None
    assert calculate({**source, 'sea_plan_qty': 1, 'open_order_net_qty': '-0.000000000001'}, pkg)['turnover_warning'] == '周转过低'
