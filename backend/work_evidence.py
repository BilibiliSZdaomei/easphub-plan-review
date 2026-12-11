"""Business evidence from submitted rounds, signed decisions and formal release."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import defer

from . import releases
from .db import Audit, Batch, MaterialEvent, Rule, RuleCatalog, User, Version, Warehouse
from .governance import effective_input
from .markets import market_key
from .material_words import description_matcher
from .part_volumes import material_key, volumes_as_of
from .periods import period_info
from .plan_overview import transport_quantities
from .plan_visibility import recorded_decision, visible_batch_filter
from .version_rows import hydrate_read_rows
from .review_recipients import eligible_reviewer
from .table_query import with_material_matches

ACTIONS = ('提交复审','保存行复审','完成终审','退回修改','转交复审','撤销明细操作','重做明细操作')
OPEN = ('SUBMITTED','IN_REVIEW')
FINISHED = ('APPROVED','REJECTED','RETURNED',releases.SPLIT)
APPROVALS = releases.APPROVED | {'APPROVAL_UNSPECIFIED'}


@dataclass(slots=True)
class Line:
    id: str
    code: str
    name: str
    local: str
    material: str
    tags: tuple
    sea: Decimal | None
    air: Decimal | None
    cm3: Decimal | None
    first_submission: bool = False
    submission_outcome: str = ''


@dataclass(slots=True)
class Round:
    batch: str
    title: str
    number: str
    market: str
    warehouse: str
    period: str
    period_day: str
    owner: str
    version: str
    seq: int
    as_of: str


@dataclass(slots=True)
class Fact:
    kind: str
    rd: Round
    line: Line
    actor: str
    at: str
    status: str = ''
    note: str = ''
    event: str = ''
    actor_name: str = ''


def grade(value):
    return str(value or '').strip().upper()


def fluid_keys(db, rule):
    sheet=db.get(RuleCatalog,(rule.id,'fluids'))
    if not sheet:
        return set(),set()
    codes=set()
    words=set()
    matcher=description_matcher(rule.package.get('keywords',{}).get('maintenance',[]))
    for entry in sheet.rows:
        source=entry['values']
        code=material_key(source.get('SKU'))
        if code:
            codes.add(code)
        words.update(matcher(str(source.get('物料描述') or '')))
    return codes,words


def material_line(row, rule, fluids, volumes):
    item=effective_input(row)
    result=with_material_matches(row,rule.package)['result']
    hits=result.get('matched_keywords') or {}
    override=result.get('override')
    tags={override} if override else {key for key,words in hits.items() if words}
    code=str(item.get('material_code') or '')
    key=material_key(code)
    fluid_codes,fluid_words=fluids
    if (not override or override=='maintenance') and (key in fluid_codes or
            ('maintenance' in tags and fluid_words.intersection(hits.get('maintenance') or []))):
        tags.add('fluids')
    match=volumes.get(key)
    sea,air=transport_quantities(item)
    return Line(row['id'],code,str(item.get('material_name') or ''),grade(item.get('local_abc')),
                grade(item.get('material_abc')),tuple(sorted(tags)),sea,air,match[0] if match else None)


def review_operations(events):
    """Count effective saves once, restoring their original author and time after redo."""
    active=[]
    undo,redo=[],[]
    for event in events:
        detail=event.detail
        if event.action=='保存行复审':
            active.append([event,True])
            undo.append(len(active)-1)
            redo.clear()
        elif event.action=='完成终审':
            active.append([event,True])
        elif event.action=='转交复审':
            undo.clear()
            redo.clear()
        elif detail.get('operation')=='复审决定':
            if event.action=='撤销明细操作' and undo:
                index=undo.pop()
                active[index][1]=False
                redo.append(index)
            elif event.action=='重做明细操作' and redo:
                index=redo.pop()
                active[index][1]=True
                undo.append(index)
    return [ev for ev,enabled in active if enabled]


def decision_groups(event):
    d=event.detail
    if d.get('line_statuses'):
        return d['line_statuses']
    if event.action!='保存行复审' or not d.get('ids'):
        return {}
    status=d.get('decision') or 'UNKNOWN'
    if status=='APPROVED' and d.get('exception_approved')!=0:
        status='EXCEPTION_APPROVED' if d.get('exception_approved')==len(d['ids']) else 'APPROVAL_UNSPECIFIED'
    return {status:d['ids']}


def collect_round(header, version, events, rule, fluids, volumes, previous_codes, assignee, historical_notes, out):
    submit=next((e for e in events if e.action=='提交复审'),None)
    returned=next((e for e in events if e.action=='退回修改'),None)
    finalized=next((e for e in events if e.action=='完成终审'),None)
    submitted=version.submitted_at or (submit.created_at if submit else '')
    is_current=header.current_id==version.id
    returned_draft=is_current and header.batch_state=='RETURNED' and version.state=='DRAFT'
    if not submitted and not returned_draft and version.state=='DRAFT':
        return
    owner=submit.user_id if submit else header.owner
    closed=version.finalized_at or (returned.created_at if returned else finalized.created_at if finalized else '')
    rd=Round(header.batch_id,header.title,header.number,market_key(header.market),header.warehouse,header.period,
             period_info(header.period,strict=False)['start'] or '',owner,version.id,version.seq,
             (submitted or closed or version.created_at)[:10])
    released=releases.round_can_release(version,header.current_id)
    source={row['id']:row for row in version.items}
    lines = {}
    for item_id, row in source.items():
        line = material_line(row,rule,fluids,volumes)
        if submitted:
            line.first_submission = (material_key(line.code) or item_id) not in previous_codes
            status = releases.status(row)
            if released and status in releases.APPROVED:
                line.submission_outcome = status
            elif version.state in FINISHED and not (version.state == 'APPROVED' and not released):
                line.submission_outcome = 'NOT_RELEASED'
            elif version.state in OPEN and header.batch_state != 'VOID':
                line.submission_outcome = 'AWAITING'
            else:
                line.submission_outcome = 'UNKNOWN'
        lines[item_id] = line
    include_reviews = out.s.role != 'planner'
    operations=review_operations(events) if include_reviews else ()
    signed=set()
    signed_notes=set()
    for ev in operations:
        for status,ids in decision_groups(ev).items():
            for key in ids:
                line=lines.get(key)
                if line is None:
                    continue
                signed.add((key,ev.user_id))
                note=str(ev.detail.get('reason') or ev.detail.get('reason_code') or historical_notes.get((ev.id,key),'') or '')
                actor_name=ev.detail.get('actor_name') or ''
                out.add(Fact('review',rd,line,ev.user_id,ev.created_at,status,note,ev.id,actor_name))
                if note:
                    signed_notes.add((key,ev.user_id,note))
                    out.add(Fact('note',rd,line,ev.user_id,ev.created_at,status,note,ev.id,actor_name))
    for item_id,line in lines.items():
        row=source[item_id]
        decision=row.get('decision') or {}
        status=decision.get('status','')
        signer=decision.get('reviewer_id') or ''
        reviewed=decision.get('reviewed_at') or ''
        note=str(decision.get('reason') or decision.get('reason_code') or '')
        signer_name=decision.get('reviewer_name') or ''
        if returned_draft:
            previous=row.get('previous_decision') or {}
            if previous.get('status') in releases.APPROVED and not row.get('return_requested'):
                continue
            out.add(Fact('fix',rd,line,owner,version.created_at,previous.get('status') or '',row.get('return_reason') or previous.get('reason') or ''))
            continue
        inherited=version.seq>1 and (bool(reviewed and submitted and reviewed<submitted) or
                                     bool(row.get('previous_decision') and decision==row['previous_decision']))
        if include_reviews and status and (item_id,signer) not in signed and not inherited:
            # A saved line can predate per-operation auditing. Never assign it to the final reviewer.
            out.add(Fact('review',rd,line,signer,reviewed,status,note,actor_name=signer_name))
        if include_reviews and status and note and not inherited and (item_id,signer,note) not in signed_notes:
            out.add(Fact('legacy_note',rd,line,signer,reviewed,status,note,actor_name=signer_name))
        release_line=released and status in releases.APPROVED
        if submitted:
            kind = 'first' if line.first_submission else 'resubmitted'
            out.add(Fact(kind,rd,line,owner,submitted,line.submission_outcome,note))
        if release_line:
            out.add(Fact('released',rd,line,signer,closed,status,note,actor_name=signer_name))
        if version.state=='RETURNED' or (version.state==releases.SPLIT and not release_line):
            out.add(Fact('returned',rd,line,returned.user_id if returned else '',closed,status,
                         note or (returned.detail.get('reason','') if returned else ''),
                         actor_name=returned.detail.get('actor_name','') if returned else ''))
        if is_current and header.batch_state in OPEN and not status:
            out.add(Fact('pending',rd,line,assignee,submitted))
    for ev in events:
        if ev.action=='转交复审':
            out.handoff(rd,ev,lines)


def read_evidence(db,user,selection,out):
    # Filter authorized round headers before loading large item payloads; no scan of article JSON per keystroke.
    query=(select(Version,Batch.id.label('batch_id'),Batch.current_id,Batch.state.label('batch_state'),Batch.title,Batch.number,
                  Batch.warehouse,Batch.period,Batch.owner,Batch.updated_at,Warehouse.market)
           .join(Batch,Version.batch_id==Batch.id).join(Warehouse,Batch.warehouse==Warehouse.code)
           .options(defer(Version.items),defer(Version.row_counts))
           .where(or_(Version.state!='DRAFT',and_(Batch.current_id==Version.id,Batch.state=='RETURNED')),
                  visible_batch_filter(db,user)).order_by(Version.batch_id,Version.seq))
    if selection.role=='planner' and selection.person:
        query=query.where(Batch.owner==selection.person)
    elif selection.person:
        person=selection.person
        involvement=select(1).where(Audit.batch_id==Version.batch_id, Audit.version_id==Version.id, Audit.action.in_(ACTIONS),
            or_(Audit.user_id==person,and_(Audit.action=='转交复审',Audit.detail['reviewer_id'].as_string()==person))).correlate(Version).exists()
        reviewed=or_(Version.reviewer_id==person,involvement,recorded_decision(db,person))
        query=query.where(or_(Batch.owner==person,reviewed) if selection.role=='combined' else reviewed)
    candidates=[]
    for h in db.execute(query):
        if selection.market and market_key(h.market)!=selection.market:
            continue
        v=h.Version
        if selection.clock=='plan':
            if not selection.in_range(period_info(h.period,strict=False)['start']):
                continue
        elif not (h.current_id==v.id and h.batch_state in (*OPEN,'RETURNED')):
            # Older records may only have a batch update time. Include their full activity envelope.
            if (v.created_at or '')[:10]>selection.end or max(h.updated_at or '',v.finalized_at or '',v.submitted_at or '')[:10]<selection.start:
                continue
        candidates.append(h)
    rule_cache={}
    last_batch=None
    previous_codes=set()
    last_seq=0
    actions=ACTIONS if selection.role!='planner' else ('提交复审','退回修改','完成终审')
    for offset in range(0,len(candidates),12):
        chunk=candidates[offset:offset+12]
        versions=[h.Version for h in chunk]
        ids=[v.id for v in versions]
        hydrate_read_rows(db,versions)
        assigned={v.reviewer_id for v in versions if v.state in OPEN and v.reviewer_id}
        reviewers={u.id:u for u in db.scalars(select(User).where(User.id.in_(assigned)))} if assigned else {}
        history=defaultdict(list)
        batch_ids={h.batch_id for h in chunk}
        for e in db.scalars(select(Audit).where(Audit.batch_id.in_(batch_ids),Audit.version_id.in_(ids),
                                                Audit.action.in_(actions)).order_by(Audit.created_at,Audit.id)):
            history[e.version_id].append(e)
        historical_notes={}
        if selection.role!='planner':
            legacy_saves=[ev.id for events in history.values() for ev in events
                          if ev.action=='保存行复审' and not ev.detail.get('reason') and 'reason_code' not in ev.detail]
            category=MaterialEvent.after['decision.reason_code'].as_string()
            for pos in range(0,len(legacy_saves),400):
                saved=select(MaterialEvent.audit_id,MaterialEvent.row_id,category).where(
                    MaterialEvent.audit_id.in_(legacy_saves[pos:pos+400]),category!='')
                historical_notes.update(((audit_id,row_id),v) for audit_id,row_id,v in db.execute(saved))
        days=defaultdict(set)
        dates={}
        for h in chunk:
            v=h.Version
            sub=v.submitted_at or next((a.created_at for a in history[v.id] if a.action=='提交复审'),None)
            dates[v.id]=date.fromisoformat((sub or v.finalized_at or v.created_at)[:10])
            days[dates[v.id]].update(row['input'].get('material_code') for row in v.items)
        lookups={day:volumes_as_of(db,codes,day) for day,codes in days.items()}
        for h in chunk:
            v=h.Version
            if v.rule_id not in rule_cache:
                rule=db.get(Rule,v.rule_id)
                rule_cache[v.rule_id]=(rule,fluid_keys(db,rule))
            rule,fluids=rule_cache[v.rule_id]
            if last_batch!=h.batch_id:
                previous_codes.clear()
                last_batch,last_seq=h.batch_id,0
            # A date or reviewer filter can skip the earlier submission of the same material.
            if v.seq>last_seq+1 and v.state!='DRAFT':
                prior=select(Version.items).where(Version.batch_id==h.batch_id,Version.seq>last_seq,
                    Version.seq<v.seq,Version.state!='DRAFT').order_by(Version.seq)
                for earlier in db.scalars(prior.execution_options(yield_per=1)):
                    previous_codes.update(material_key(row['input'].get('material_code')) or row['id'] for row in earlier)
            assignee=v.reviewer_id if eligible_reviewer(reviewers.get(v.reviewer_id),h) else ''
            collect_round(h,v,history[v.id],rule,fluids,lookups[dates[v.id]],previous_codes,assignee,historical_notes,out)
            if v.state!='DRAFT':
                previous_codes.update(material_key(row['input'].get('material_code')) or row['id'] for row in v.items)
                last_seq=v.seq
            db.expire(v,['items'])
