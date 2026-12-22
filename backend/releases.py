"""Packing authorization from immutable review rounds."""
from io import BytesIO
from itertools import chain

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from .db import Version
from .governance import effective_input, valid_amount

SPLIT = 'RELEASED_WITH_RETURNS'
APPROVED = frozenset(('APPROVED', 'EXCEPTION_APPROVED', 'BATCH_APPROVED'))
REJECTED = frozenset(('REJECTED','RETURNED'))


def status(row):
    return (row.get('decision') or {}).get('status')


def released_versions(db, batch, version_id=None, *, through_seq=None):
    query=select(Version).where(Version.batch_id==batch.id,
        (Version.state==SPLIT) | ((Version.state=='APPROVED') & (Version.id==batch.current_id)))
    if through_seq is not None:
        query = query.where(Version.seq <= through_seq)
    if version_id:
        version=db.scalar(query.where(Version.id==version_id))
        if version is None:raise HTTPException(404,'本计划没有该版的放行记录')
        return [version]
    return db.scalars(query.order_by(Version.seq))


def round_can_release(version, current_id):
    return version.state == SPLIT or (version.state == 'APPROVED' and version.id == current_id
                                     and all(status(row) in APPROVED for row in version.items))


def release_rows(db, batch, version_id=None, *, through_seq=None):
    for version in released_versions(db,batch,version_id,through_seq=through_seq):
        if not round_can_release(version,batch.current_id):
            continue
        for row in version.items:
            if status(row) in APPROVED:
                yield version, row


def unique_materials(codes):
    """Match the import, release and order ledgers without changing displayed material codes."""
    keys = set()
    for code in codes:
        key = str(code or "").strip().casefold()
        if not key:
            raise HTTPException(422, "请填写物料号")
        if key in keys:
            raise HTTPException(422, f"物料号重复：{code}，请合并同一物料后再操作")
        keys.add(key)
    return keys


def ensure_new_materials(db, batch, codes):
    supplied = unique_materials(codes)
    for version, row in release_rows(db, batch):
        code = row['input']['material_code']
        if code.strip().casefold() in supplied:
            raise HTTPException(409, f'{code} 已在第 {version.seq} 版放行，请从本次修改中移除')


def _packing_quantity(value):
    if value is None or not str(value).strip():
        return 0
    # An exception approval can retain a non-quantity from the original plan.
    # Keep it visible as text instead of silently authorizing a made-up number.
    amount = valid_amount(value)
    return amount if amount is not None and '%' not in str(value) else str(value)


def packing_workbook(db, batch, lang, version_id=None):
    headers = ('计划编号','放行版本','物料号','物料名称','核准海运量','核准空运量','复审决定','逐行复审员','逐行审核时间（UTC）','放行时间（UTC）') if lang!='en' else (
        'Plan number','Release version','Material number','Description','Approved sea qty','Approved air qty','Decision','Reviewer','Line reviewed (UTC)','Released (UTC)')
    rows=release_rows(db,batch,version_id)
    first=next(rows,None)
    book=Workbook(write_only=True)
    ws=book.create_sheet('备料清单' if lang!='en' else 'Released lines')
    ws.freeze_panes='D2'
    for n,width in enumerate((27,14,23,44,17,17,22,23,31,31),1):
        ws.column_dimensions[get_column_letter(n)].width=width
    ws.append(headers)
    count=0
    suspect=[]
    for version,row in chain([first] if first else [], rows):
        item=effective_input(row)
        d=row['decision']
        exception=d['status']=='EXCEPTION_APPROVED'
        decision=('例外批准' if exception else '批准') if lang!='en' else ('Exception approved' if exception else 'Approved')
        values=[batch.number,version.seq,item['material_code'],item.get('material_name'),_packing_quantity(item.get('sea_plan_qty')),
                _packing_quantity(item.get('air_plan_qty')),decision,d.get('reviewer_name'),d.get('reviewed_at'),version.finalized_at]
        if any(isinstance(v,str) for v in values[4:6]):
            suspect.append((version.seq,item['material_code'],values[4],values[5]))
        cells=[]
        for value in values:
            if isinstance(value,str):
                cell=WriteOnlyCell(ws,value=ILLEGAL_CHARACTERS_RE.sub('',value)); cell.data_type='s'
                cells.append(cell)
            else:cells.append(value)
        ws.append(cells)
        count+=1
    ws.auto_filter.ref=f'A1:J{count+1}'
    info=book.create_sheet('核对范围' if lang!='en' else 'Release scope')
    info.column_dimensions['A'].width=28
    for col in 'BCD':
        info.column_dimensions[col].width=44
    scope=('V'+str(first[0].seq)) if version_id and first else ('累计放行' if lang!='en' else 'All releases')
    def note(*parts):
        cells=[]
        for v in parts:
            cell=WriteOnlyCell(info,value=ILLEGAL_CHARACTERS_RE.sub('',str(v)))
            cell.data_type='s'
            cells.append(cell)
        info.append(cells)
    note('计划 / Plan',batch.number)
    note('范围 / Scope',scope)
    note('仓库 / Warehouse',getattr(batch,'warehouse',''))
    note('放行行数 / Released lines',count)
    note('核对 / Check','以计划编号、放行版本、物料号核对授权。重复下载不新增放行。' if lang!='en' else 'Match plan, release version and material. Repeat downloads do not create new releases.')
    note('数量待核 / Check quantities',len(suspect))
    if suspect:
        note('版本 / Version','物料 / Material','海运 / Sea','空运 / Air')
        for problem in suspect:
            note(*problem)
    output=BytesIO()
    book.save(output)
    return output.getvalue(), first[0].seq if version_id and first else None
