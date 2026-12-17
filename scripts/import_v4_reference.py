"""Install the trusted V4 reference tables, template sheets and lookup index."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.db import transaction
from backend import template_1217
from backend.v4_sources import BASELINE_SOURCE, SOURCE_1217, pack, read_reference, store, unpack


def install_workbook(db, workbook):
    from backend.reference_archive import install

    diagnostics = {}
    parsed = read_reference(workbook, diagnostics, require_full=True)
    if parsed[0] not in (BASELINE_SOURCE, SOURCE_1217):
        raise ValueError('请使用原始 V4-1217 工作簿，核对价格、体积及不可运输方式。')
    if parsed[0] == SOURCE_1217:
        # A matching price/volume digest alone says nothing about the other
        # worksheets. Never publish a planner's working copy to all accounts.
        layout = template_1217.extract_layout(workbook)
        pair = {k: v[:2] for k, v in unpack(parsed[1]).items()}
        digest, payload = pack(pair)
        if digest != BASELINE_SOURCE:
            raise ValueError('核对原价格与体积数据失败')
        store(db, (digest, payload, len(pair)), diagnostics)
        store(db, (template_1217.LAYOUT_ID, layout, 0))
    store(db, parsed, diagnostics)
    install(db, parsed, workbook)
    return parsed, diagnostics


def install_desktop_reference(db, root):
    """The internal desktop checkout already has this file. Public packages do not."""
    from backend.models import V4Source
    from backend.reference_archive import archive_id

    source = root / '计划审核逻辑V4-1217.xlsx'
    if not source.is_file():
        return
    has_tables = db.query(V4Source.id).filter_by(id=archive_id(SOURCE_1217)).first()
    if has_tables and db.query(V4Source.id).filter_by(id=template_1217.LAYOUT_ID).first():
        return
    blob = source.read_bytes()
    # Do not publish a planner's working copy to other accounts on this computer.
    if sha256(blob).hexdigest() != template_1217.ORIGINAL_SHA256:
        print('已跳过非原版的 V4-1217 文件，请使用原始工作簿初始化。', file=sys.stderr)
        return
    if has_tables:
        store(db, (template_1217.LAYOUT_ID, template_1217.extract_layout(blob), 0))
    else:
        install_workbook(db, blob)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path)
    args = parser.parse_args()
    try:
        with transaction() as db:
            parsed, diagnostics = install_workbook(db, args.workbook.read_bytes())
    except ValueError as exc:
        parser.error(str(exc))
    print(f'重复值冲突或无效数据涉及 {len(diagnostics)} 个物料，详见行详情。')
    label = 'V4-1217 价格、体积与空运限制' if parsed[0] == SOURCE_1217 else 'V4-1211 价格与体积'
    print(f'已安装 {label}数据源及完整的价格、体积工作表，共 {parsed[2]} 个物料。')
    if parsed[0] == SOURCE_1217:
        print('已安装 V4-1217 八表模板所需的原版说明、Review Logic 和三张物料清单。')


if __name__=='__main__':
    main()
