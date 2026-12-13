"""Install the private lookup columns from the official V4-1211 workbook."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.db import transaction
from backend.v4_sources import BASELINE_SOURCE, read_reference, store


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workbook',type=Path)
    args=parser.parse_args()
    diagnostics={}
    parsed=read_reference(args.workbook.read_bytes(),diagnostics)
    if parsed[0]!=BASELINE_SOURCE:
        parser.error('价格和体积数据与标准 1211 不一致，请使用原始 1211 规则工作簿。')
    with transaction() as db:
        store(db,parsed,diagnostics)
    print(f'重复值冲突或无效数据涉及 {len(diagnostics)} 个物料，详见行详情。')
    print(f'已安装 V4-1211 价格与体积数据源，共 {parsed[2]} 个物料。')


if __name__=='__main__':
    main()
