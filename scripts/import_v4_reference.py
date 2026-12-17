"""Install the private lookup columns from the official V4 reference workbook."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.db import transaction
from backend.v4_sources import BASELINE_SOURCE, SOURCE_1217, pack, read_reference, store, unpack


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workbook',type=Path)
    args=parser.parse_args()
    diagnostics={}
    parsed=read_reference(args.workbook.read_bytes(),diagnostics)
    if parsed[0] not in (BASELINE_SOURCE, SOURCE_1217):
        parser.error('请使用原始 V4-1217 工作簿，核对价格、体积及不可运输方式。')
    with transaction() as db:
        if parsed[0] == SOURCE_1217:
            pair = {k: v[:2] for k, v in unpack(parsed[1]).items()}
            digest, payload = pack(pair)
            if digest != BASELINE_SOURCE:
                parser.error('核对原价格与体积数据失败')
            store(db, (digest, payload, len(pair)), diagnostics)
        store(db, parsed, diagnostics)
    print(f'重复值冲突或无效数据涉及 {len(diagnostics)} 个物料，详见行详情。')
    label = 'V4-1217 价格、体积与空运限制' if parsed[0] == SOURCE_1217 else 'V4-1211 价格与体积'
    print(f'已安装 {label}数据源，共 {parsed[2]} 个物料。')


if __name__=='__main__':
    main()
