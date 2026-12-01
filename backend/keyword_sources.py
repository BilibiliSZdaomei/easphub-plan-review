"""Compare plan material classifications under two published or candidate dictionaries."""
from .governance import apply_governance
from .rules import match_material_type


def classification_impact(items, package, keywords):
    new = {**package, 'keywords': keywords}
    labels = {'small':'小件','manual':'用品精品','no_stock':'不备货','maintenance':'保养件','dangerous':'危包','normal':'普通件'}

    def label(item, basis):
        hits, override = match_material_type(item, basis)
        groups = [override] if override else [key for key in labels if hits.get(key)]
        return '、'.join(labels[key] for key in groups) if groups else '普通件'

    changed = 0
    examples = []
    for source in items:
        item,_=apply_governance(source, package)
        before, after = label(item, package), label(item, new)
        if before != after:
            changed += 1
            if len(examples) < 30:
                examples.append({'material_code':item['material_code'],'material_name':item.get('material_name'),
                                 'before':before,'after':after})
    return {'total':len(items),'changed':changed,'examples':examples}
