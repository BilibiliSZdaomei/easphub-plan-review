"""Personal and warehouse-scoped team work records. Reads committed business data."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select

from .api_common import context
from .auth import role as require_role
from .db import Audit, Batch, UsageDay, User, Version, begin_report_snapshot
from .plan_visibility import visible_batch_filter
from .numbers import serial
from .roles import has_role
from .snapshot_scope import shared_access
from .usage_retention import REPORT_DAYS
from .work_rounds import ACTIONS
from .work_evidence import APPROVALS, read_evidence
from .review_efficiency import ReviewEfficiency, pending_final
from .work_analysis import WorkAnalysis, Lens, Dimension

router=APIRouter()
CURRENT={'fix','pending'}
PLANNER={'first','resubmitted','released','returned','fix','pending'}
REVIEWER={'review','note','legacy_note','released','pending'}
TAGS={'maintenance','fluids','manual','small','dangerous','no_stock'}
BLANK='__blank__'


@dataclass
class Selection:
    scope: str
    role: str
    person: str
    clock: str
    start: str
    end: str
    interval: str
    market: str
    local: str
    material: str
    tag: str
    warehouse: str = ''

    def in_range(self,day):
        return bool(day and self.start<=day[:10]<=self.end)

    def matches(self,line):
        return ((not self.local or self.local==(line.local or BLANK)) and
                (not self.material or self.material==(line.material or BLANK)) and
                (not self.tag or self.tag in (line.tags or ('ordinary',))))


def bucket(day,interval):
    if interval=='day':
        return day[:10]
    d=date.fromisoformat(day[:10])
    if interval=='week':
        y,w,_=d.isocalendar()
        return f'{y}-W{w:02}'
    if interval=='quarter':
        return f'{d.year}-Q{(d.month-1)//3+1}'
    return day[:7]


def key(f):
    return f.rd.version,f.line.id


def last_by_line(rows):
    latest={}
    for f in rows:
        previous=latest.get(key(f))
        if previous is None or (f.at,f.event)>(previous.at,previous.event):
            latest[key(f)]=f
    return list(latest.values())


def volumes(rows):
    sums=[Decimal(0),Decimal(0)]
    missing=[False,False]
    matched=0
    for f in rows:
        l=f.line
        matched+=l.cm3 is not None
        for i,qty in enumerate((l.sea,l.air)):
            if qty is None or (qty and l.cm3 is None):
                missing[i]=True
            elif l.cm3 is not None:
                sums[i]+=qty*l.cm3
    def result(n,incomplete):
        return None if not n and incomplete else serial(n/1_000_000)
    return {'rows':len(rows),'matched':matched,'partial':any(missing),
            'sea':result(sums[0],missing[0]),'air':result(sums[1],missing[1]),'total':result(sum(sums),any(missing))}


def first_round_summary(rows):
    fields = ('released', 'not_released', 'pending', 'unknown', 'exceptions')
    plans = {}
    for fact in rows:
        line, rd = fact.line, fact.rd
        if not line.first_submission:
            continue
        if rd.batch not in plans:
            plans[rd.batch] = dict.fromkeys(fields, 0)
            plans[rd.batch].update(batch=rd.batch, title=rd.title, number=rd.number, last_at=fact.at)
        plan = plans[rd.batch]
        plan['last_at'] = max(plan['last_at'], fact.at)
        outcome = line.submission_outcome
        if outcome in APPROVALS:
            plan['released'] += 1
            plan['exceptions'] += outcome == 'EXCEPTION_APPROVED'
        elif outcome == 'NOT_RELEASED':
            plan['not_released'] += 1
        elif outcome == 'AWAITING':
            plan['pending'] += 1
        else:
            plan['unknown'] += 1
    ordered = sorted(plans.values(), key=lambda plan: (plan['last_at'], plan['number'], plan['batch']), reverse=True)
    return {'total': {key: sum(plan[key] for plan in ordered) for key in fields}, 'plans': ordered}


def quality_groups(rows):
    groups={}
    for f in rows:
        rd=f.rd
        band='1–50' if rd.size<=50 else '51–500' if rd.size<=500 else '501+'
        key='|'.join((rd.warehouse,rd.rule_id,band))
        g=groups.setdefault(key,dict(key=key,warehouse=rd.warehouse,standard=rd.standard,band=band,
                                  rows=0,references=0,gaps=0,missing=0,exceptions=0,unexplained=0))
        g['rows']+=1
        g['references']+=f.line.reference_missing is not None
        g['gaps']+=bool(f.line.reference_missing)
        g['missing']+=f.line.cm3 is None
        if f.line.submission_outcome=='EXCEPTION_APPROVED':
            g['exceptions']+=1
            g['unexplained']+=not f.line.decision_note
    return list(groups.values())


class Evidence:
    def __init__(self,s,efficiency=False,focus='',page=1):
        self.s=s
        self.ready=[]
        self.efficiency=ReviewEfficiency(s,focus,page) if efficiency else None
        self.by=defaultdict(list)
        self.people=set()
        self.classes={'local':set(),'material':set()}
        self.transfers=[]
        self.incomplete=set()

    def add(self,f):
        s=self.s
        if s.role=='planner':
            if f.kind not in PLANNER: return
            members=(f.rd.owner,)
        elif s.role=='reviewer':
            if f.kind not in REVIEWER: return
            members=(f.actor,)
        elif f.kind in ('released','returned'):
            # Credit the planner and the reviewer responsible for the outcome, once per line.
            members=(f.rd.owner,f.actor)
        elif f.kind in ('first','resubmitted','fix'):
            members=(f.rd.owner,)
        else:
            members=(f.actor,)
        day=f.rd.period_day if s.clock=='plan' else f.at
        if not (s.clock=='activity' and f.kind in CURRENT) and not s.in_range(day):
            if not day and s.matches(f.line) and (not s.person or s.person in members) and s.in_range(f.rd.as_of):
                self.incomplete.add(key(f))
            return
        self.people.update(member for member in members if member)
        if s.person and s.person not in members:
            return
        self.classes['local'].add(f.line.local or BLANK)
        self.classes['material'].add(f.line.material or BLANK)
        if not s.matches(f.line):
            return
        if f.kind=='legacy_note' or (f.kind=='review' and (not f.actor or not f.at or f.status in ('APPROVAL_UNSPECIFIED','UNKNOWN'))) or (f.kind=='first' and f.status=='UNKNOWN'):
            self.incomplete.add(key(f))
        self.by[f.kind].append(f)

    def check_ready(self,rd,version,assignee,lines,events):
        ready=pending_final(rd,version,assignee,lines,self.s,events)
        if ready:
            self.ready.append(ready)

    def handoff(self,rd,ev,lines):
        s=self.s
        if s.role=='planner' or not s.in_range(rd.period_day if s.clock=='plan' else ev.created_at):
            return
        d=ev.detail
        sender=d.get('from_reviewer_id') or ev.user_id
        recipient=d.get('reviewer_id') or ''
        if s.person and s.person not in (sender,recipient):
            return
        matching=[k for k,line in lines.items() if s.matches(line)]
        if not matching:
            return
        self.people.update(x for x in (sender,recipient) if x)
        reviewed=pending=None
        if 'handoff_rows' in d:
            reviewed=sum(k in d['handoff_rows'] for k in matching)
            pending=len(matching)-reviewed
        elif d.get('progress') and len(matching)==len(lines):
            reviewed=d['progress']['reviewed']
            pending=d['progress']['pending']
        self.transfers.append({'batch':rd.batch,'title':rd.title,'version':rd.version,'seq':rd.seq,'at':ev.created_at,
                               'from':sender,'to':recipient,'from_name':d.get('from_reviewer_name'),'to_name':d.get('reviewer_name'),
                               'reviewed':reviewed,'pending':pending})

    def report(self,metric,q,sku,page,people_names,visits,include_detail=True,volume_stage='',cohort='',exact_note=False):
        by=self.by
        source_reviews=by['review']
        by['review']=last_by_line(source_reviews)
        by['submitted']=by['first']+by['resubmitted']
        for status,label in [('AWAITING','awaiting'),('EXCEPTION_APPROVED','first_exception')]:
            by[label]=[f for f in by['first'] if f.status==status]
        by['first_closed']=[f for f in by['first'] if f.status in APPROVALS or f.status=='NOT_RELEASED']
        by['first_not_released']=[f for f in by['first_closed'] if f.status=='NOT_RELEASED']
        by['first_released']=[f for f in by['first_closed'] if f.status in APPROVALS]
        by['approved']=[f for f in by['review'] if f.status in APPROVALS]
        by['exception']=[f for f in by['approved'] if f.status=='EXCEPTION_APPROVED']
        by['released_exception']=[f for f in by['released'] if f.status=='EXCEPTION_APPROVED']
        by['regular']=[f for f in by['approved'] if f.status in ('APPROVED','BATCH_APPROVED')]
        by['rejected']=[f for f in by['review'] if f.status in ('REJECTED','RETURNED')]
        by['annotated']=last_by_line(by['note']+by['legacy_note'])
        planner=self.s.role=='planner'
        combined=self.s.role=='combined'
        if combined:
            by['involved']=last_by_line(by['submitted']+by['review'])
        primary=by['involved'] if combined else by['submitted' if planner else 'review']
        by['missing']=[f for f in primary if f.line.cm3 is None]
        by['first_exception']=[f for f in primary if f.line.first_submission and f.line.submission_outcome=='EXCEPTION_APPROVED']
        by['quality']=primary
        by['source_gap']=[f for f in primary if f.line.reference_missing]
        by['without_reason']=[f for f in primary if f.line.submission_outcome=='EXCEPTION_APPROVED' and not f.line.decision_note]
        by['unknown_first']=[f for f in primary if f.line.first_submission and f.line.submission_outcome=='UNKNOWN']
        reasons=Counter(f.note.strip() or '' for f in (by['rejected'] if not planner and not combined else by['returned']))
        counts={k:len(by[k]) for k in ('first','resubmitted','first_closed','first_released','first_not_released','first_exception','released_exception','awaiting','review','approved','regular','exception','rejected','released','returned','pending','fix','annotated','missing')}
        counts.update(plans=len({f.rd.batch for f in primary}),notes=len({f.event for f in by['note']}),
                      transfers=len(self.transfers),legacy=len(self.incomplete), legacy_notes=len(by['legacy_note']))
        if combined:
            counts['involved']=len(primary)
            counts['submitted_plans']=len({f.rd.batch for f in by['submitted']})
            counts['reviewed_plans']=len({f.rd.batch for f in by['review']})
        # Each person gets credit for their work; the team's count deduplicates across people as well.
        person_counts=defaultdict(set)
        market_counts=defaultdict(lambda:defaultdict(set))
        trend=defaultdict(Counter)
        if planner or combined:
            for f in by['submitted']:
                person_counts[f.rd.owner].add(key(f))
        if not planner:
            for f in source_reviews:
                person_counts[f.actor].add(key(f))
        series=[('lines',by['submitted'] if combined else primary),('released',by['released']),
                ('returned',by['returned'] if planner or combined else by['rejected']),('pending',by['pending']),('fix',by['fix'])]
        if combined:
            series.append(('review',by['review']))
        for label,entries in series:
            for f in entries:
                market_counts[f.rd.market][label].add(key(f))
                if label not in CURRENT:
                    day=f.rd.period_day if self.s.clock=='plan' else f.at
                    if day:
                        trend[bucket(day,self.s.interval)][label]+=1
        distributions={k:Counter() for k in ('local','material','tags')}
        for f in primary:
            distributions['local'][f.line.local or BLANK]+=1
            distributions['material'][f.line.material or BLANK]+=1
            distributions['tags'].update(f.line.tags)
        returned=defaultdict(list)
        for f in by['returned'] if planner or combined else by['rejected']:
            returned[f.line.code].append(f)
        frequent=[{'code':code,'name':rows[0].line.name,'count':len(rows)} for code,rows in sorted(returned.items(),key=lambda p:(-len(p[1]),p[0]))[:10]]
        backlog=defaultdict(list)
        for f in by['fix']+by['pending']:
            backlog[(f.rd.batch,f.kind)].append(f)
        oldest=sorted(({'batch':rows[0].rd.batch,'title':rows[0].rd.title,'version':rows[0].rd.version,'seq':rows[0].rd.seq,
                        'kind':rows[0].kind,'at':rows[0].at,'count':len(rows)} for rows in backlog.values()),key=lambda x:(x['at'],x['batch']))[:10]
        from .review_workflow import elapsed
        today=datetime.now(timezone.utc).isoformat()
        wait=[]
        for rows in backlog.values():
            rd=rows[0].rd
            wait.append(dict(batch=rd.batch,number=rd.number,warehouse=rd.warehouse,version=rd.version,
                             phase=rd.phase,seconds=elapsed(rd.phase_since,today),count=len(rows)))
        wait.sort(key=lambda x:(x['seconds'] is None,-(x['seconds'] or 0),x['number']))
        selected = by[metric] if include_detail else []
        if include_detail and metric=='missing' and volume_stage:
            selected = [f for f in by[volume_stage] if f.line.cm3 is None]
        if cohort:
            selected=[f for f in selected if '|'.join((f.rd.warehouse,f.rd.rule_id,
                      '1–50' if f.rd.size<=50 else '51–500' if f.rd.size<=500 else '501+'))==cohort]
        if sku:
            selected=[f for f in selected if f.line.code.strip().casefold()==sku.strip().casefold()]
        needle=q.strip().casefold()
        if exact_note and metric in ('returned','rejected'):
            selected=[f for f in selected if f.note.strip()==q.strip()]
        elif needle:
            selected=[f for f in selected if needle in ' '.join((f.line.code,f.line.name,f.rd.title,f.rd.number,f.note)).casefold()]
        selected=sorted(selected,key=lambda f:(f.at,f.rd.number,f.line.code),reverse=True)
        total=len(selected)
        page=min(page,max(1,(total+29)//30))
        def serialize(f):
            return {'batch':f.rd.batch,'title':f.rd.title,'number':f.rd.number,'period':f.rd.period,'market':f.rd.market,
                    'version':f.rd.version,'seq':f.rd.seq,'warehouse':f.rd.warehouse,'standard':f.rd.standard,
                    'source_gap':f.line.reference_missing,'code':f.line.code,'name':f.line.name,
                    'local':f.line.local,'material':f.line.material,'tags':f.line.tags,'at':f.at,'as_of':f.rd.as_of,
                    'actor':f.actor_name or people_names.get(f.actor,''),'status':f.status,'note':f.note,'kind':f.kind,'event':f.event,'missing':f.line.cm3 is None}
        return {'quality':quality_groups(primary),'wait':wait,'reasons':reasons.most_common(10),
                'counts':counts,'first_round':first_round_summary(by['first'] if planner else primary),
                'volume':{k:volumes(by[k]) for k in VOLUME_STAGES[self.s.role]},
                'distribution':distributions,'trend':dict(sorted(trend.items())),'markets':{m:{k:len(v) for k,v in dims.items()} for m,dims in market_counts.items()},
                'members':[{'id':k,'name':people_names.get(k,''),'lines':len(v)} for k,v in sorted(person_counts.items(),key=lambda p:-len(p[1]))],
                'options':{**{k:sorted(v) for k,v in self.classes.items()},'people':[{'id':k,'name':people_names.get(k,'')} for k in sorted(self.people,key=lambda k:people_names.get(k,''))] if self.s.scope=='team' else []},
                'transfers':sorted(self.transfers,key=lambda v:v['at'],reverse=True),'frequent':frequent,'oldest':oldest,'visits':visits,
                'detail':{'page':page,'pages':max(1,(total+29)//30),'total':total,'rows':[serialize(f) for f in selected[(page-1)*30:page*30]]}}


VOLUME_STAGES={'planner':('first','resubmitted','released'),'reviewer':('review','released'),
               'combined':('first','resubmitted','review','released')}


@router.get('/work-records/people')
def team_work_people(ctx=Depends(context,scope='function')):
    db,user=ctx
    require_role(user,'ADMIN')
    visible=visible_batch_filter(db,user)
    # Keep past contributors selectable after transfers, changes to warehouse access or deactivation.
    contributors=select(Batch.owner).where(visible).union(
        select(Version.reviewer_id).join(Batch,Batch.id==Version.batch_id).where(visible),
        select(Audit.user_id).join(Batch,Batch.id==Audit.batch_id).where(visible,Audit.action.in_(ACTIONS)))
    known=set(db.scalars(contributors))
    allowed=set(user.warehouses)
    roster=select(User.id,User.name,User.active,User.warehouses).order_by(User.name,User.id)
    return [{'id':u.id,'name':u.name} for u in db.execute(roster)
            if u.id in known or (u.active and set(u.warehouses)<=allowed)]


METRICS=PLANNER|REVIEWER|{'quality','unknown_first','source_gap','without_reason','submitted','awaiting','first_closed','first_released','first_not_released','first_exception','approved','regular','exception','rejected','annotated','missing'}


@router.get('/work-records')
def work_records(scope:Literal['me','team']='me', role:Literal['planner','reviewer','combined']='planner',
                 clock:Literal['activity','plan']='activity',interval:Literal['day','week','month','quarter']='month',
                 start:date|None=None,end:date|None=None,person:str='',market:str='',local:str='',material:str='',
                 tag:str='',metric:str='',q:str='',sku:str='',page:int=Query(1,ge=1),
                 include_detail:bool=True,volume_stage:str='',cohort:str='',exact_note:bool=False,
                 efficiency:bool=False,focus:Literal['','revised','exceptions','declined','measured']='',
                 analysis:Lens='',dimension:Dimension='tags',warehouse:str='',standard:str='',
                 template:Literal['','zh','en']='',size:Literal['','small','medium','large']='',ctx=Depends(context,scope='function')):
    db,user=ctx
    if scope=='team':
        require_role(user,'ADMIN')
    else:
        if role=='combined':
            raise HTTPException(403,'仅管理员可查看团队工作记录')
        require_role(user,'REVIEWER' if role=='reviewer' else 'PLANNER')
        if person and person!=user.id:
            raise HTTPException(403,'仅可查看本人的工作记录')
        person=user.id
    today=datetime.now(timezone.utc).date()
    start=start or today.replace(day=1)
    end=end or today
    metric=metric or {'planner':'submitted','reviewer':'review','combined':'involved'}[role]
    stages=VOLUME_STAGES[role]
    valid_metric=metric in METRICS or (role=='combined' and metric=='involved')
    if role=='combined' and person and market:
        raise HTTPException(422,'请选择一个市场或一名人员')
    if end<start or not valid_metric or (tag and tag not in TAGS | {'ordinary'}) or (volume_stage and (volume_stage not in stages or metric!='missing')):
        raise HTTPException(422,'请选择有效的统计范围')
    begin_report_snapshot(db)
    s=Selection(scope,role,person,clock,start.isoformat(),end.isoformat(),interval,market,local,material,tag)
    s.warehouse=warehouse
    if analysis in ('experience','versions','outcomes') and (scope!='team' or role!='combined' or person):
        raise HTTPException(403,'仅管理员可查看汇总分析')
    if analysis:
        lens=WorkAnalysis(s,analysis,dimension,standard,size)
        lens.read(db,user)
        result=lens.report(db,user,template=bool(template))
        if analysis=='outcomes' and template:
            from .observation_sheet import sheet
            return sheet(result['template'],template)
        return dict(ready=[],analysis=dict(kind=analysis,**result),options=dict(people=[],**lens.options()))
    output=Evidence(s,efficiency,focus,page)
    read_evidence(db,user,s,output)
    ready=sorted(output.ready,key=lambda r:(not r['since'],r['since'] or '',r['number']))
    if output.efficiency:
        options={key:sorted(values) for key,values in output.efficiency.classes.items()}
        return dict(ready=ready,efficiency=output.efficiency.report(),options=dict(options,people=[]))
    ids=output.people | {f.actor for facts in output.by.values() for f in facts if f.actor and not f.actor_name}
    names={}
    ordered_ids=sorted(ids)
    for pos in range(0,len(ordered_ids),500):
        names.update(db.execute(select(User.id,User.name).where(User.id.in_(ordered_ids[pos:pos+500]))).all())
    visits_from=max(start,today-timedelta(days=REPORT_DAYS-1))
    if scope=='me':
        visit_ids=[user.id]
    else:
        visit_ids=[i for i,warehouses in db.execute(select(User.id,User.warehouses)) if set(warehouses)<=set(user.warehouses) and (not person or i==person)]
    visits=db.scalar(select(func.sum(UsageDay.views)).where(UsageDay.user_id.in_(visit_ids),UsageDay.day.between(visits_from,end))) or 0
    result=output.report(metric,q,sku,page,names,{'count':int(visits),'from':visits_from.isoformat(),'to':min(end,today).isoformat()},include_detail,volume_stage,cohort,exact_note)
    from .plan_values import template_volumes
    result['can_fill']=not template_volumes() and has_role(user,'REVIEWER') and shared_access(db,user)[1]
    result['ready']=ready
    return result
