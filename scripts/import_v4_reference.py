"""Install the trusted V4 reference tables, template sheets and lookup index."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.db import transaction
from backend import template_1217
from backend.catalog_setup import LIMIT, restore_catalogs, verify_layout
from backend.models import V4Source
from backend.reference_archive import archive_id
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
    if parsed[0] == SOURCE_1217:
        restore_catalogs(db)
    return parsed, diagnostics


def install_desktop_reference(db, root):
    """The internal desktop checkout already has this file. Public packages do not."""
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


def install_supplement(db, blob, *, check=False):
    """Reuse the local, complete 1217 tables. Validate before taking an existing instance offline."""
    from io import BytesIO
    from zipfile import ZipFile
    from zlib import decompress

    verify_layout(blob)
    index = db.get(V4Source, SOURCE_1217)
    tables = db.get(V4Source, archive_id(SOURCE_1217))
    if not index or not tables or not index.material_count or tables.material_count != index.material_count:
        raise ValueError("原实例缺少完整的 1217 价格和体积，请核对原数据目录。")
    if sha256(decompress(index.payload)).hexdigest() != SOURCE_1217:
        raise ValueError("原实例的 1217 价格和体积索引校验失败。")
    with ZipFile(BytesIO(tables.payload)) as archive:
        if not {"价格.xml", "体积.xml"} <= set(archive.namelist()) or archive.testzip() is not None:
            raise ValueError("原实例的价格和体积工作表不完整。")
    installed = db.get(V4Source, template_1217.LAYOUT_ID)
    if installed:
        verify_layout(installed.payload)
    if check:
        print("已核验内部补充资料和原实例的价格、体积。")
        return
    if not installed:
        store(db, (template_1217.LAYOUT_ID, blob, 0))
    changes = restore_catalogs(db)
    print(f"八表模板已就绪，补齐 {len(changes)} 个标准的分类清单。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--supplement', action='store_true', help='仅补齐已核验的原版工作表')
    parser.add_argument('--check', action='store_true', help='仅核验补充包和已有价格体积')
    args = parser.parse_args()
    try:
        with transaction() as db:
            if args.supplement:
                with args.workbook.open("rb") as file:
                    install_supplement(db, file.read(LIMIT + 1), check=args.check)
                return
            if args.check:
                parser.error("--check 仅用于核验补充包")
            blob = args.workbook.read_bytes()
            if sha256(blob).hexdigest() == template_1217.ORIGINAL_SHA256:
                # The automatic installation path may be repeated with a retained original.
                if all(db.get(V4Source, key) is not None for key in
                       (SOURCE_1217, archive_id(SOURCE_1217), template_1217.LAYOUT_ID)):
                    restore_catalogs(db)
                    print("已沿用原有 V4-1217 八表模板并检查分类清单。")
                    return
            parsed, diagnostics = install_workbook(db, blob)
    except ValueError as exc:
        parser.error(str(exc))
    print(f'重复值冲突或无效数据涉及 {len(diagnostics)} 个物料，详见行详情。')
    label = 'V4-1217 价格、体积与空运限制' if parsed[0] == SOURCE_1217 else 'V4-1211 价格与体积'
    print(f'已安装 {label}数据源及完整的价格、体积工作表，共 {parsed[2]} 个物料。')
    if parsed[0] == SOURCE_1217:
        print('已安装 V4-1217 八表模板所需的原版说明、Review Logic 和三张物料清单。')


if __name__=='__main__':
    main()
