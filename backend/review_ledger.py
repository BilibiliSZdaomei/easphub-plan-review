"""Version-scoped review progress and immutable handoff records."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from io import BytesIO

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from .audit_identity import actor_label
from .db import Audit, Version

STATUS = {
    'PENDING': ('待复审','Pending'), 'APPROVED': ('批准','Approved'),
    'BATCH_APPROVED': ('整批通过','Batch approved'), 'EXCEPTION_APPROVED': ('例外批准','Exception approved'),
    'REJECTED': ('不批准','Rejected'), 'RETURNED': ('退回修改','Changes requested'),
    'APPROVAL_UNSPECIFIED': ('批准（旧记录未区分例外）','Approved (type not recorded)'),
}
ACTIONS = {'放行备料':'Released for ordering','保存行复审':'Row review','领取复审':'Claim','转交复审':'Handoff','撤销明细操作':'Undo',
           '重做明细操作':'Redo','完成终审':'Final decision','退回修改':'Return plan'}

def at_handoff(at, event_id, frozen):
    # UUIDs identify events but are not a clock. Peers at a legacy handoff's exact
    # timestamp cannot be attributed to either side of the boundary.
    return (at<frozen.created_at) | ((at==frozen.created_at)&(event_id==frozen.id))


def has_tied_events(db,batch,version,frozen):
    if not frozen:
        return False
    return db.scalar(select(Audit.id).join(Version,Version.id==Audit.version_id).where(Audit.batch_id==batch.id,
                     Version.batch_id==batch.id,Version.seq<=version.seq,Audit.created_at==frozen.created_at,
                     Audit.id!=frozen.id).limit(1)) is not None


def progress(items):
    counts=Counter((row.get('decision') or {}).get('status') or 'PENDING' for row in items)
    return {'total':len(items),'reviewed':len(items)-counts['PENDING'],'pending':counts['PENDING'],
            'approved':counts['APPROVED']+counts['BATCH_APPROVED'],'exception':counts['EXCEPTION_APPROVED'],
            'rejected':counts['REJECTED'],'returned':counts['RETURNED']}


def capture_handoff(items):
    # Notes shared by a batch operation are stored once.
    notes={}
    signed={}
    for row in items:
        d=row.get('decision') or {}
        if d.get('status'):
            note=d.get('reason') or ''
            signed[row['id']]=[d['status'],d.get('reviewer_name'),d.get('reviewed_at'),notes.setdefault(note,len(notes)),d.get('reviewer_id')]
    return {'progress':progress(items),'handoff_rows':signed,'handoff_notes':list(notes)}


def status_groups(items, ids):
    groups=defaultdict(list)
    wanted=set(ids)
    for r in items:
        if r['id'] in wanted:
            groups[(r.get('decision') or {}).get('status') or 'PENDING'].append(r['id'])
    return dict(groups)


def transfers(db, batch, version, latest=False):
    details=Audit.detail
    query=(select(Audit.id,Audit.created_at,details['from_reviewer_name'].as_string(),
                  details['reviewer_name'].as_string(),details['progress'])
           .where(Audit.batch_id==batch.id,Audit.version_id==version.id,Audit.action=='转交复审')
           .order_by(Audit.created_at.desc(),Audit.id.desc()))
    return [{'id':id_,'at':at,'sender':sender,'recipient':recipient,'progress':counts}
            for id_,at,sender,recipient,counts in db.execute(query.limit(1) if latest else query)]


def lines(db,batch,version,handoff=''):
    frozen=None
    if handoff:
        frozen=db.scalar(select(Audit).where(Audit.id==handoff,Audit.batch_id==batch.id,Audit.version_id==version.id,Audit.action=='转交复审'))
        if frozen is None:
            raise HTTPException(404,'本版本没有这次转交记录')
        if 'handoff_rows' not in frozen.detail:
            raise HTTPException(409,'此次转交未保存当时的逐行状态')
    rows=[]
    source_rows=version.items
    if frozen and frozen.detail.get('material_trace'):
        from .db import MaterialEvent
        from .material_capture import handoff_snapshot
        records=db.scalars(select(MaterialEvent).where(MaterialEvent.audit_id==frozen.id)
                           .order_by(MaterialEvent.code,MaterialEvent.row_id).execution_options(yield_per=128))
        source_rows=(handoff_snapshot(record) for record in records)
    for row in source_rows:
        source=row['input']
        if frozen:
            stored=frozen.detail['handoff_rows'].get(row['id'])
            status,reviewer,at,note=(stored[0],stored[1],stored[2],frozen.detail['handoff_notes'][stored[3]]) if stored else ('PENDING',None,None,None)
            signer=stored[4] if stored and len(stored)>4 else None
        else:
            d=row.get('decision') or {}
            status,reviewer,at,note=d.get('status') or 'PENDING',d.get('reviewer_name'),d.get('reviewed_at'),d.get('reason')
            signer=d.get('reviewer_id')
        rows.append({'id':row['id'],'code':source['material_code'],'name':source.get('material_name'),'status':status,
                     'reviewer':reviewer,'reviewer_id':signer,'at':at,'note':note})
    return rows,frozen.detail['progress'] if frozen else progress(version.items),frozen


def reviewer_totals(rows):
    counts={}
    for row in rows:
        if row['status']=='PENDING':continue
        key=row['reviewer_id'] or row['reviewer'] or ''
        group=counts.setdefault(key,{'id':key,'name':row['reviewer'],'reviewed':0,'APPROVED':0,'EXCEPTION_APPROVED':0,'REJECTED':0,'RETURNED':0})
        group['reviewed']+=1
        status='APPROVED' if row['status']=='BATCH_APPROVED' else row['status']
        group[status]=group.get(status,0)+1
    return sorted(counts.values(),key=lambda g:(-g['reviewed'],g['name'] or '',g['id']))


def list_page(db,batch,version,handoff,q,status,page):
    rows,counts,frozen=lines(db,batch,version,handoff)
    reviewers=reviewer_totals(rows)
    if status and status not in STATUS:
        raise HTTPException(422,'无效的复审状态')
    needle=q.strip().casefold()
    rows=[r for r in rows if (not status or r['status']==status or status=='APPROVED' and r['status']=='BATCH_APPROVED')
          and (not needle or any(needle in (r[k] or '').casefold() for k in ('code','name','reviewer')))]
    size=25
    page=min(max(page,1),max(1,(len(rows)+size-1)//size))
    history=transfers(db,batch,version)
    if frozen:
        history=[item for item in history if at_handoff(item['at'],item['id'],frozen)]
    return {'items':rows[(page-1)*size:page*size],'total':len(rows),'page':page,'page_size':size,'progress':counts,
            'transfers':history,'reviewers':reviewers,'ambiguous_handoff':has_tied_events(db,batch,version,frozen)}


def workbook(db,batch,version,handoff='',lang='zh-CN'):
    en=lang=='en'
    def t(zh,english): return english if en else zh
    def label(status): return STATUS.get(status,(status,status))[int(en)] if status else None
    def utc(value):
        if not value:return None
        try:
            dt=datetime.fromisoformat(value)
            return (dt.astimezone(timezone.utc) if dt.tzinfo else dt).replace(tzinfo=None)
        except (ValueError,TypeError):return str(value)
    book=Workbook(write_only=True)
    def append(ws,values,header=False):
        cells=[]
        for value in values:
            if isinstance(value,str):value=ILLEGAL_CHARACTERS_RE.sub('',value)
            cell=WriteOnlyCell(ws,value=value)
            if isinstance(value,str):cell.data_type='s'
            if isinstance(value,datetime):cell.number_format='yyyy-mm-dd hh:mm:ss'
            if header:
                cell.font=Font(color='FFFFFF',bold=True)
                cell.fill=PatternFill('solid',fgColor='3265A6')
            cells.append(cell)
        ws.append(cells)
    def sheet(title,cols,widths):
        ws=book.create_sheet(title)
        ws.freeze_panes='A2'
        for n,width in enumerate(widths,1):ws.column_dimensions[get_column_letter(n)].width=width
        append(ws,cols,True)
        return ws
    rows,counts,frozen=lines(db,batch,version,handoff)
    scope=t('本版当前状态','Current version state') if not frozen else t('转交时状态','At handoff')
    overview=sheet(t('记录范围','Report scope'),[t('项目','Field'),t('内容','Value')],[23,64])
    for key,value in [(t('计划编号','Plan number'),batch.number),(t('计划名称','Plan'),batch.title),(t('版本','Version'),version.seq),
                      (t('范围','Scope'),scope),(t('转交时间（UTC）','Handoff time (UTC)'),utc(frozen.created_at) if frozen else None),
                      (t('已审','Reviewed'),counts['reviewed']),(t('待审','Pending'),counts['pending'])]:
        append(overview,[key,value])
    cols=[t('物料号','Material number'),t('物料名称','Material name'),t('复审决定','Review decision'),t('复审员','Reviewer'),t('审核时间（UTC）','Reviewed at (UTC)'),t('备注','Note')]
    detail=sheet(t('逐行复审','Line reviews'),cols,[22,36,22,32,25,50])
    for r in rows:
        signer=actor_label(r['reviewer'],'REVIEWER',lang) if r['status']!='PENDING' else None
        append(detail,[r['code'],r['name'],label(r['status']),signer,utc(r['at']),r['note']])
    detail.auto_filter.ref=f'A1:F{len(rows)+1}'
    team=sheet(t('复审员统计','Reviewer totals'),[t('复审员','Reviewer'),t('已审','Reviewed'),t('批准','Approved'),
                t('例外批准','Exception approved'),t('不批准','Rejected'),t('退回修改','Changes requested')],[32,14,14,18,14,20])
    for g in reviewer_totals(rows):
        append(team,[actor_label(g['name'],'REVIEWER',lang),g['reviewed'],g['APPROVED'],g['EXCEPTION_APPROVED'],g['REJECTED'],g['RETURNED']])
    handoffs=sheet(t('转交记录','Handoffs'),[t('转交时间（UTC）','Handoff at (UTC)'),t('转出人','From'),t('接手人','To'),
             t('总行数','Total'),t('已审','Reviewed'),t('待审','Pending'),t('批准','Approved'),t('例外批准','Exception approved'),t('不批准','Rejected'),t('退回修改','Changes requested')],[25,32,32,13,13,13,13,18,15,20])
    for h in reversed(transfers(db,batch,version)):
        if frozen and not at_handoff(h['at'],h['id'],frozen):continue
        c=h['progress'] or {}
        append(handoffs,[utc(h['at']),actor_label(h['sender'],'REVIEWER',lang),actor_label(h['recipient'],'REVIEWER',lang),
                         *(c.get(k) for k in ('total','reviewed','pending','approved','exception','rejected','returned'))])
    from .material_trail_workbook import activity_title, append_report_sheets
    legacy = append_report_sheets(book,db,batch,version,handoff=handoff,lang=lang)
    book.active=book.sheetnames.index(activity_title(lang))
    if legacy:
        append(overview,[t('历史记录范围','Legacy coverage'),t('旧版仅展示当时留存的字段。','Older operations show only the fields recorded at the time.')])
    if has_tied_events(db,batch,version,frozen):
        append(overview,[t('交接截止口径','Handoff boundary'),t('其他同一时刻的记录先后不明，未列入本次交接。','Other events with the same timestamp were excluded because their order is unknown.')])
    output=BytesIO()
    book.save(output)
    return output.getvalue()

