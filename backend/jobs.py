from copy import deepcopy
import time
import threading
from sqlalchemy import select, or_, and_, update, case
from .db import SessionLocal, Job, Version, Batch, Rule, DATA, now,NotificationEvent,Notification,User
from .adapters import parse_file, FIELDS
from .rules import calculate, number, V3_REQUIRED_SALES
from .roles import has_role
from .review_recipients import can_receive
from . import capacity, file_store

FILES=DATA/'files'
FILES.mkdir(parents=True,exist_ok=True)

from .exporting import EXECUTION_FORMAT, execution_basis, export_workbook

# Successful polling/processing progress, used only by the production probe.
WORKER_PROGRESS = {}

def file_validation(items,kind,package=None):
    problems=[]
    for item in items:
        if kind in ('standard','legacy','v2','v3'):
            errors=calculate(item,package)['errors']
        elif kind=='plan':
            errors=[]
            for field in ('sea_plan_qty','air_plan_qty'):
                try:
                    value=number(item.get(field))
                    if value is None or value<0:
                        raise ValueError('请输入非负数量')
                except ValueError as exc:
                    errors.append({'field':field,'message':FIELDS[field]+'：'+str(exc)})
        else:
            continue
        for error in errors:
            problems.append({'file':item['source']['file'],'sheet':item['source']['sheet'],'row':item['source']['row'],
                             'material_code':item['material_code'],'repair_hint':'核对源文件后重新导入',**error})
    return problems


def parse_upload(payload):
    lookup=None
    if payload.get('validation_rule_id'):
        from . import v4, v4_sources
        with SessionLocal() as db:
            rule=db.get(Rule,payload['validation_rule_id'])
            if rule and v4.is_v4(rule.package):
                lookup=v4_sources.reference(db,rule.package.get('v4_source')) or None
    return parse_file(file_store.read(FILES/payload['file_id']), payload['filename'], payload['kind'],
                      payload.get('mapping'), payload['net_mode'], payload.get('sheet_name'), reference_lookup=lookup)


def validated_upload(payload, package):
    result = parse_upload(payload)
    existing = {(issue['row'], issue['field']) for issue in result['issues']}
    result['validation'] = []
    for issue in file_validation(result['items'], result['kind'], package):
        if (issue['row'], issue['field']) not in existing:
            target = result['issues'] if issue['field'] in V3_REQUIRED_SALES else result['validation']
            target.append(issue)
    from openpyxl.utils import get_column_letter
    by_row = {item['source']['row']:item for item in result['items']}
    positions = result.get('field_positions', {})
    for group in ('issues','validation'):
        for issue in result[group]:
            item = by_row.get(issue['row'],{})
            field = issue['field']
            keys = ('sea_plan_qty','air_plan_qty') if field=='plan_quantities' else (field,)
            original = (item.get('source_formulas') or {}).get(field,{}).get('formula', item.get('source_values',{}).get(field))
            issue.setdefault('raw_value',str(original)[:160] if original is not None else '')
            issue.update(severity='block' if group=='issues' else 'review',
                         cell=', '.join(get_column_letter(positions[k]+1)+str(issue['row']) for k in keys if k in positions))
    result['issues'].sort(key=lambda issue: issue['row'])
    return result


LEASE_SECONDS = 300


def _owned(job_id, attempt):
    return (Job.id == job_id, Job.state == "RUNNING", Job.attempts == attempt)


def _renew(job_id, attempt, stop, worker):
    while not stop.wait(LEASE_SECONDS / 4):
        try:
            with SessionLocal.begin() as db:
                changed = db.execute(update(Job).where(*_owned(job_id, attempt))
                                     .values(lease=time.time()+LEASE_SECONDS)).rowcount
            if not changed:
                return
            WORKER_PROGRESS[worker] = time.time()
        except Exception:
            # Lost connections cannot confer ownership. Publication always rechecks it.
            continue


def run_job(job_id, attempt=None):
    if attempt is None:
        # Synchronous/test callers may start an unclaimed job directly.
        with SessionLocal.begin() as db:
            db.execute(update(Job).where(Job.id==job_id, Job.state=="QUEUED")
                       .values(state="RUNNING", attempts=Job.attempts+1, lease=time.time()+LEASE_SECONDS))
            attempt = db.scalar(select(Job.attempts).where(Job.id==job_id, Job.state=="RUNNING"))
            if attempt is None:
                return
    stop = threading.Event()
    renewal = threading.Thread(target=_renew, args=(job_id,attempt,stop,threading.get_ident()), daemon=True)
    renewal.start()
    try:
        _process(job_id, attempt)
    except Exception as exc:
        with SessionLocal.begin() as db:
            db.execute(update(Job).where(*_owned(job_id, attempt))
                       .values(state="FAILED", error=str(exc)[:1000], finished_at=now()))
    finally:
        stop.set()
        renewal.join(timeout=1)


def _process(job_id, attempt):
    with SessionLocal() as db:
        job=db.scalar(select(Job).where(*_owned(job_id, attempt)))
        if not job:
            return
        payload=job.payload
        kind=job.kind
        rule_id=payload.get('validation_rule_id') if kind=='import' else None
        rule=db.get(Rule,rule_id) if rule_id else None
        validation_package=rule.package if rule else None
        if kind=='export' and 'execution' not in payload and payload.get('version_id'):
            # Jobs queued before the upgrade still refer to a frozen revision and optional filtered rows.
            version=db.get(Version,payload['version_id'])
            metadata=payload.get('metadata') or {}
            if version and version.state==metadata.get('版本状态') and version.revision==metadata.get('来源修订号'):
                batch=db.get(Batch,version.batch_id)
                payload['execution']=execution_basis(version.state,version.items,batch.current_id==version.id)
    if kind=='import':
        result=validated_upload(payload, validation_package)
        result["issues_total"] = len(result.get("issues", []))
        result["validation_total"] = len(result.get("validation", []))
    elif kind=='export':
        capacity.require_space()
        if 'catalog' in payload:
            from .plan_reference_excel import catalog_source
            with SessionLocal() as db:
                payload['_catalog'] = catalog_source(db, payload['catalog'], FILES, payload['items'])
        def append_activity(book):
            from .material_trail import append_activity_sheets
            codes={r['input']['material_code'] for r in payload['items']} if payload.get('filtered') else None
            with SessionLocal() as history_db:
                batch=history_db.get(Batch,payload['batch_id'])
                version=history_db.get(Version,payload['version_id'])
                append_activity_sheets(book,history_db,batch,version,lang=payload.get('activity_lang','zh-CN'),
                                       codes=codes,until=tuple(payload['activity_until']))
        content=export_workbook(payload, FILES, append_activity=append_activity if 'activity_until' in payload else None)
        capacity.require_space()
        file_id=job_id+'.xlsx'
        result={'file_id':file_id,'filename':payload['filename'],'rows':len(payload['items']),'execution_format':EXECUTION_FORMAT}
    else:raise ValueError('未知任务类型')
    # Conditional update takes the database write lock before the file becomes visible.
    with SessionLocal.begin() as db:
        changed = db.execute(update(Job).where(*_owned(job_id, attempt))
                             .values(state="DONE", result=result, finished_at=now(), error=None)).rowcount
        if changed and kind == "export":
            file_store.save(FILES / file_id, content)


def claim_job(*, with_attempt=False, prefer_import=False):
    available = or_(Job.state=="QUEUED", and_(Job.state=="RUNNING", Job.lease < time.time()))
    # One lane prioritizes validation. The other remains FIFO even during upload bursts.
    order = [Job.created_at, Job.id]
    if prefer_import:
        order.insert(0, case((Job.kind=="import", 0), else_=1))
    with SessionLocal.begin() as db:
        candidate = db.execute(select(Job.id, Job.attempts).where(available)
                               .order_by(*order).with_for_update(skip_locked=True).limit(1)).first()
        if not candidate:
            return None
        jid, previous = candidate
        count = db.execute(update(Job).where(Job.id==jid, Job.attempts==previous, available)
                           .values(state="RUNNING", lease=time.time()+LEASE_SECONDS, attempts=previous+1)).rowcount
        if count:
            return (jid, previous+1) if with_attempt else jid


def worker_loop(stop, prefer_import=False):
    from .usage_retention import prune_if_due
    from .storage import tick
    while not stop.is_set():
        try:
            deliver_notifications()
            job=claim_job(with_attempt=True,prefer_import=prefer_import)
            if job:run_job(*job)
            else:stop.wait(.4)
            WORKER_PROGRESS[threading.get_ident()] = time.time()
            prune_if_due()
            if not job and not stop.is_set():
                tick()
        except Exception:
            stop.wait(1)

def deliver_notifications():
    import hashlib
    with SessionLocal.begin() as db:
        event=db.scalar(select(NotificationEvent).where(or_(NotificationEvent.state=='QUEUED',and_(NotificationEvent.state=='RUNNING',NotificationEvent.lease<time.time()))).order_by(NotificationEvent.created_at).with_for_update(skip_locked=True).limit(1))
        if event is None:return False
        eid=event.id
        won=db.execute(update(NotificationEvent).where(NotificationEvent.id==eid,or_(NotificationEvent.state=='QUEUED',and_(NotificationEvent.state=='RUNNING',NotificationEvent.lease<time.time()))).values(state='RUNNING',lease=time.time()+30,attempts=NotificationEvent.attempts+1)).rowcount
        if not won:return False
    try:
        with SessionLocal.begin() as db:
            event=db.get(NotificationEvent,eid);p=event.payload
            candidates=select(User).where(User.active.is_(True))
            audience=p.get('audience')
            if audience is not None:
                candidates=candidates.where(User.id.in_(audience))
            for u in db.scalars(candidates):
                if p['warehouse'] not in u.warehouses:continue
                if audience is not None:
                    if not can_receive(u,p['warehouse'],audience[u.id]):continue
                elif p.get('recipient'):
                    if u.id!=p['recipient']:continue
                    if p.get('reviewers') or p.get('kind')=='TRANSFERRED':
                        if u.id==p['owner'] or not has_role(u,'REVIEWER'):continue
                elif p['reviewers']:
                    if not has_role(u,'REVIEWER') or u.id==p['owner']:continue
                elif u.id!=p['owner']:continue
                nid=hashlib.sha256((eid+u.id).encode()).hexdigest()[:32]
                if not db.get(Notification,nid):db.add(Notification(id=nid,user_id=u.id,batch_id=p['batch_id'],warehouse=p['warehouse'],text=p['text'],
                    occurred_at=event.created_at,kind=p.get('kind'),version_id=p.get('version_id')))
            event.state='DONE';event.error=None
        return True
    except Exception as e:
        with SessionLocal.begin() as db:
            event=db.get(NotificationEvent,eid);event.state='RUNNING';event.lease=time.time()+min(300,2**min(event.attempts,8));event.error=type(e).__name__
        return False

def start_workers(count=2):
    from .mail_delivery import delivery_loop
    from .workflow_smtp import smtp_enabled
    stop=threading.Event();threads=[]
    for lane in range(count):
        t=threading.Thread(target=worker_loop,args=(stop, count>1 and lane==0),daemon=True);t.start();threads.append(t)
    if smtp_enabled():
        mail_thread=threading.Thread(target=delivery_loop,args=(stop,),name='workflow-smtp',daemon=True)
        mail_thread.start();threads.append(mail_thread)
    return stop,threads

if __name__=='__main__':
    from .db import init_db
    init_db();stop,threads=start_workers()
    try:
        for thread in threads:thread.join()
    except KeyboardInterrupt:stop.set()
