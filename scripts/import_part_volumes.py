"""Load a dated DMS export or its private, two-column equivalent."""
import argparse
from datetime import date
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.db import transaction
from backend.part_volumes import import_volumes, read_volume_master


def main():
    parser = argparse.ArgumentParser(description='导入欧洲物料单件体积（cm³）')
    parser.add_argument('csv', type=Path)
    parser.add_argument('--as-of', required=True, type=date.fromisoformat, help='主数据日期 YYYY-MM-DD')
    args = parser.parse_args()
    try:
        with args.csv.open(encoding='utf-8-sig', newline='') as stream:
            records, total = read_volume_master(stream)
        with transaction() as db:
            added = import_volumes(db, records, args.as_of)
    except (OSError, UnicodeError, ValueError) as error:
        parser.exit(1, str(error) + '\n')
    print(f'{args.as_of} · {total} 行 · 有效物料 {len(records)} 个 · 新增 {added} 个')


if __name__ == '__main__':
    main()
