"""Compile editable source descriptions into the terms consumed by Python and Excel."""
from copy import deepcopy
from hashlib import sha256
import json
import re

from .material_words import description_matcher
from .rules import KEYWORDS_1130


_GROUPS = {'maintenance': ('maintenance', 'fluids'), 'manual': ('accessories',)}
_DESCRIPTION = {'maintenance': '物料描述', 'fluids': '物料描述', 'accessories': '备件名称 英文'}
# Hash only the multiset of classification descriptions. SKU, ordering and non-classification
# fields such as mileage and procurement notes do not change the Excel classification.
_REFERENCE = {
    'maintenance': (20, '0cd6b98e340cb81c9171b9a3b65f49c3822dc995024c84b7fb838d2db9214da0'),
    'fluids': (17, 'cb960739e92538cd1a2902d0a59b44e499ddb73a465111c9f7ef12e65edb90e1'),
    'accessories': (1098, 'c50a6b18e9e0fb69be07dc644f91516fb9485e24b36aefaf253645a2a31bb35a'),
}
# The reference accessories sheet contains 18 descriptions deliberately left outside its
# manual-review glossary. Recognize them on first import even when someone adds a row
# before the first publication. Store fingerprints, never customer descriptions or SKUs.
_REFERENCE_UNCLASSIFIED = frozenset("""
    0a40ee461cfa2c13e3459747 2794e42d50e2cbaf5eca2238 314ccacdc67a286f8f239820
    3669be22dc359e8806eae3c8 3941e889e0b63ebb8aac8558 3fcc5724d3b85b9598cdc225
    5997c6f2dbc8c2b777bf2618 73e5bc1fdbc23a2fbdb8b42e 7861af3f607a8e9578113ce0
    99adfefa84bf4722f2e71a4d a9861b15ae2d23e9dc2bfee1 aef06c132e544e1abf3269f3
    beb084ac4c7ab2bca92d395b c0fb6e4dea3921a26305e56a cb149a3c403a7c2bf159d223
    e1e4817caeb3e8d751193f8c e7f76b429b37a689c16f406f ee4f91c3d3afc2c74b0587f3
""".split())
# The reference Excel also checks these independently of the three description lists.
# The two maintenance labels can come from the ABC field, the manual words from Review Logic.
_SUPPLEMENT = {
    'maintenance': {'保养件', 'Maintenance'},
    'manual': {'后备箱垫', '保养手册', '标定', '小行程件', '装置'},
}
_GENERIC = {
    '油', '液', '滤', '工具', '备件', '配件', '零件', '物料', '用品', '精品', '总成', '组件',
    '产品', '保养', '套件', '附件', '其他', '其它', 'oil', 'fluid', 'filter', 'tool', 'tools',
    'part', 'parts', 'kit', 'accessory', 'accessories', 'assembly', 'n/a', 'none',
}


def _descriptions(catalogs, kind):
    return [str(row.get(_DESCRIPTION[kind]) or '').strip() for row in catalogs.get(kind, ())]


def _is_reference(kind, names):
    count, signature = _REFERENCE[kind]
    if len(names) != count:
        return False
    data = json.dumps(sorted(v.casefold() for v in names), ensure_ascii=False, separators=(',', ':'))
    return sha256(data.encode('utf-8')).hexdigest() == signature


def is_reference_catalogs(catalogs):
    return all(_is_reference(kind, _descriptions(catalogs, kind)) for kind in _DESCRIPTION)


def _specific_description(name):
    # For an unseen product family keep the whole supplied description. Extracting generic
    # pieces (e.g. 油 or 工具) would change classifications of unrelated materials.
    folded = name.casefold()
    if folded in _GENERIC or len(folded) < 2:
        return False
    if re.search(r'[\u3400-\u9fff]', name):
        return sum(ch.isalpha() for ch in name) >= 2
    return bool(re.search(r'[a-zA-Z]{3}', name)) and not re.fullmatch(r'(?=.*\d)[\w./+-]+', name)


def _compile_group(group, kinds, now, old, previous, bound):
    current_names = [name for kind in kinds for name in now[kind] if name]
    original_names = [name for kind in kinds for name in old[kind] if name]
    if not bound and all(_is_reference(kind, now[kind]) for kind in kinds):
        # A first upload of the reference source must preserve every published decision,
        # including deliberately unclassified accessory entries and local rule exceptions.
        return list(previous)

    standard = KEYWORDS_1130[group]
    candidates = list(dict.fromkeys([*previous, *standard]))
    matches = description_matcher(candidates)
    original_support = {word for name in set(original_names) for word in matches(name)}
    current_support = {word for name in set(current_names) for word in matches(name)}
    original_labels = {name.casefold() for name in original_names}
    current_labels = {name.casefold() for name in current_names}
    supplements = _SUPPLEMENT[group]
    words = []
    for word in previous:
        backed = word in current_support
        if word not in standard and word.casefold() in original_labels:
            backed = word.casefold() in current_labels
        independent = group == 'maintenance' and word in supplements
        inherited = word not in original_support and (bound or word not in standard or word in supplements)
        if backed or independent or inherited:
            words.append(word)
    # An intentional local exclusion stays excluded while its original sources exist.
    for word in standard:
        if bound and word not in previous and word in current_support and word not in original_support:
            words.append(word)

    seen = {word.casefold() for word in words}
    covered = description_matcher(dict.fromkeys([*words, *standard]))
    for kind in kinds:
        if not old[kind] and _is_reference(kind, now[kind]):
            continue
        for name in now[kind]:
            folded = name.casefold()
            if folded in original_labels or folded in seen or covered(name) or not _specific_description(name):
                continue
            if kind == 'accessories' and not old[kind]:
                if sha256(folded.encode('utf-8')).hexdigest()[:24] in _REFERENCE_UNCLASSIFIED:
                    continue
            words.append(name)
            seen.add(folded)
    return words


def compile_catalog_keywords(catalogs, previous_keywords, *, previous_catalogs=None, baseline=False):
    """Compile against the *source* version on every preview/publication, never against a prior preview.

    previous_catalogs contains raw source rows keyed by their original Chinese headers.
    baseline is for binding the known 1130 reference sheets to an existing published package.
    """
    result = deepcopy(previous_keywords)
    if baseline:
        if not is_reference_catalogs(catalogs):
            raise ValueError('初始绑定需要完整的 1130 原始分类清单')
        return result
    now = {kind: _descriptions(catalogs, kind) for kind in _DESCRIPTION}
    old = {kind: _descriptions(previous_catalogs or {}, kind) for kind in _DESCRIPTION}
    for group, kinds in _GROUPS.items():
        bound = previous_catalogs is not None and any(kind in previous_catalogs for kind in kinds)
        result[group] = _compile_group(group, kinds, now, old, previous_keywords[group], bound)
    return result
