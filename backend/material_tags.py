"""Material labels shared by the type and name cells, filters and exported rows."""
import re

from .governance import effective_input
from .rules import match_material_type


TAG_COLUMNS = ('material_name', 'material_type')
# Order also defines the five indicator columns in the calculation sheet.
CLASS_GROUPS = (('small','小件'),('no_stock','不备货'),('manual','用品精品'),('maintenance','保养件'),('dangerous','危包'))
TAG_ORDER = [label for _, label in CLASS_GROUPS] + ['大体积', '大金额', '中金额', '高单价', '高单价大体积']
_EMPTY = {'', '0', '否', '无', '普通', '常规', '无标记', '正常', '不适用', 'false', 'no', 'n', 'n/a', '-', '—'}
_YES = {'是', '有', '1', 'true', 'yes', 'y'}
_SEPARATOR = re.compile(r'[、，,；;]')


def with_material_matches(row, package):
    if row['result'].get('basis_pending') and package is not None:
        # A quantity-only plan has no inventory calculation, but its frozen
        # standard can still identify material types from a code or name.
        hits, override = match_material_type(effective_input(row), package)
        return {**row, 'result':{**row['result'], 'matched_keywords':hits, 'override':override}}
    return row


def material_tags(row, package=None, *, source=None):
    """Use the selected version's evidence. A legacy yes flag cannot identify which threshold was met."""
    result = with_material_matches(row, package)['result']
    hits, override = result.get('matched_keywords') or {}, result.get('override')
    labels = [label for key, label in CLASS_GROUPS if (override == key if override else hits.get(key))]
    if source is None:
        source = effective_input(row)
    flag = source.get('large_value_flag')
    if flag:
        for part in _SEPARATOR.split(str(flag)):
            value = part.strip()
            folded = value.casefold()
            if folded in _EMPTY:
                continue
            label = '高单价大体积' if folded in _YES else value
            if label not in labels:
                labels.append(label)
    return labels
