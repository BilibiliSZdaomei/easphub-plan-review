"""Explicit planner choices when a reimport contains an adjusted sea quantity."""
from .numbers import number, serial


ADJUSTED_HEADERS = ('调整后计划', 'Revised plan')


def adjustment_header(headers):
    matches = [title for title in headers if title in ADJUSTED_HEADERS]
    if len(matches) > 1:
        raise ValueError('调整后计划列重复，请只保留一列')
    return matches[0] if matches else None


def read_adjusted_quantity(raw):
    value = number(raw)
    if value is None or value < 0 or str(raw).strip().endswith('%'):
        raise ValueError('调整后计划须填写非负数量')
    return serial(value)


def note_difference(differences, source_row, code, sea, adjusted, *, blank_means_zero):
    try:
        original = number(sea)
    except ValueError:
        original = None
    if original is None and sea in (None, '') and blank_means_zero:
        original = 0
    if original != number(adjusted):
        differences.append({'row': source_row, 'material_code': code, 'sea': sea, 'adjusted': adjusted})


def available_adjustments(result, released_codes):
    return [change for change in result.get('adjusted_quantities', ())
            if change['material_code'].casefold() not in released_codes]


def selected_adjustments(changes, selection):
    if selection is None:
        if changes:
            raise ValueError(f"有 {len(changes)} 行调整后计划与海运计划不同，请先选择采用哪一列")
        return {}
    amounts = {change['row']: change['adjusted'] for change in changes}
    if (not isinstance(selection, list) or len(selection) > len(amounts)
            or any(type(row) is not int or row not in amounts for row in selection)
            or len(selection) != len(set(selection))):
        raise ValueError('调整后计划的行号无效，请重新检查文件')
    return {row: amounts[row] for row in selection}
