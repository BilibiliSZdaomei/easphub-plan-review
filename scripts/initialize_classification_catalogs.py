"""Attach the original 1130 sheets to an existing standard without changing its calculations."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from backend.adapters import MAX_BYTES
from backend.catalog_data import is_reference_catalogs
from backend.catalog_store import CATALOG_NAMES, initialized_sheets, parse_sheet, replace_sheet
from backend.db import Audit, CatalogDraft, Rule, transaction
from backend.markets import EUROPE
from backend.rules import is_v3_1130


def initialize(db, blob, rule_id=None):
    query = select(Rule).where(Rule.state == 'PUBLISHED', Rule.active.is_(True))
    if rule_id:
        query = query.where(Rule.id == rule_id)
    else:
        query = query.where(Rule.scope == 'DEFAULT', Rule.scope_code == EUROPE)
    rule = db.scalar(query.with_for_update())
    if not rule or not is_v3_1130(rule.package):
        raise ValueError('未找到现行 1130 标准')
    if initialized_sheets(db, rule.id):
        return '标准已有分类清单，本次跳过'
    if db.get(CatalogDraft, rule.id):
        raise ValueError('此标准已有维护草稿，请在分类清单中继续导入')
    parsed = {kind: parse_sheet(blob, kind) for kind in CATALOG_NAMES}
    if not is_reference_catalogs({kind: rows for kind, (_, rows) in parsed.items()}):
        raise ValueError('初始化仅适用于原始 1130 分类清单。更新过的清单请在页面预览并发布')
    counts = {}
    for kind, (columns, rows) in parsed.items():
        replace_sheet(db, rule.id, kind, columns, rows)
        counts[CATALOG_NAMES[kind]] = len(rows)
    db.add(Audit(user_id='local-setup', action='初始化分类清单',
                 detail={'rule_id': rule.id, 'sha256': sha256(blob).hexdigest(), 'sheets': counts}))
    db.flush()
    return '，'.join(f'{name} {n} 行' for name, n in counts.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workbook', required=True, type=Path)
    parser.add_argument('--rule-id', help='默认选择欧洲通用现行标准')
    args = parser.parse_args()
    try:
        with args.workbook.open('rb') as file:
            blob = file.read(MAX_BYTES + 1)
        with transaction() as db:
            result = initialize(db, blob, args.rule_id)
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + '\n')
    print(result)


if __name__ == '__main__':
    main()
