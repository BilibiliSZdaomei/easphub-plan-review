"""Explicit planner choices when a reimport contains revised transport quantities."""
from .numbers import number, serial


QUANTITY_RECEIPT_VERSION = 3  # Includes independent air adjustments in previews.
SEA_HEADERS = ('海运调整后数量', '调整后计划', 'Revised plan', 'Revised sea quantity')
AIR_HEADERS = ('空运调整后数量', 'Revised air quantity')
ADJUSTED_HEADERS = SEA_HEADERS + AIR_HEADERS
TRIAL_HEADERS = {'trial_sea_qty': SEA_HEADERS, 'trial_air_qty': AIR_HEADERS}


def adjustment_header(headers, choices=SEA_HEADERS):
    matches = [title for title in headers if title in choices]
    if len(matches) > 1:
        raise ValueError('调整后计划列重复，请只保留一列')
    return matches[0] if matches else None


def read_adjusted_quantity(raw):
    value = number(raw)
    if value is None or value < 0 or str(raw).strip().endswith('%'):
        raise ValueError('调整后计划须填写非负数量')
    return serial(value)


def note_difference(differences, source_row, code, declared, adjusted, *, blank_means_zero, mode="sea"):
    try:
        original = number(declared)
    except ValueError:
        original = None
    if original is None and declared in (None, '') and blank_means_zero:
        original = 0
    if original != number(adjusted):
        if not differences or differences[-1]['row'] != source_row:
            differences.append({'row': source_row, 'material_code': code})
        differences[-1][mode] = declared
        differences[-1]['adjusted' if mode == 'sea' else 'adjusted_air'] = adjusted


def available_adjustments(result, released_codes):
    return [change for change in result.get('adjusted_quantities', ())
            if change['material_code'].casefold() not in released_codes]


def selected_adjustments(changes, selection, mode="sea"):
    field = "adjusted" if mode == "sea" else "adjusted_air"
    changes = [c for c in changes if field in c]
    label = "海运" if mode == "sea" else "空运"
    if selection is None:
        if changes:
            raise ValueError(f"有 {len(changes)} 行调整后计划与{label}计划不同，请先选择采用哪一列")
        return {}
    amounts = {change['row']: change[field] for change in changes}
    if (not isinstance(selection, list) or len(selection) > len(amounts)
            or any(type(row) is not int or row not in amounts for row in selection)
            or len(selection) != len(set(selection))):
        raise ValueError('调整后计划的行号无效，请重新检查文件')
    return {row: amounts[row] for row in selection}
