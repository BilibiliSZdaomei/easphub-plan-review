"""Snapshot workflow mail and its recipients in the plan transition transaction."""
import hashlib
from threading import Lock
import time
from sqlalchemy import case, func, select, update

from .account_email import notification_email
from .db import Audit, User, Warehouse, WorkflowMail
from .governance import effective_input
from .mail_relevance import REMINDERS, supersede_tasks
from .quantity_review import quantities
from .rules import REASON_LABELS
from .markets import market_key
from .releases import APPROVED, REJECTED, status
from .review_ledger import progress

_scan_lock = Lock()
_next_address_scan = 0.0
ADDRESS_SCAN_INTERVAL = 10
ADDRESS_RECHECK_SECONDS = 900
PREVIEW_ROWS = 5
PREVIEW_REASON_CHARS = 180


def recover_waiting_addresses(db,stamp,is_authorized):
    """Catch concurrent edits and externally imported addresses, without rescanning the entire outbox."""
    global _next_address_scan
    tick = time.monotonic()
    if tick < _next_address_scan or not _scan_lock.acquire(blocking=False):
        return
    try:
        if tick < _next_address_scan:
            return
        _next_address_scan = tick + ADDRESS_SCAN_INTERVAL
    finally:
        _scan_lock.release()

    mail = WorkflowMail
    waiting = (mail.state == 'WAITING_EMAIL', mail.next_attempt_at <= stamp)
    rows = db.execute(select(mail,User).join(User,User.id==mail.recipient_id).where(*waiting)
                      .order_by(mail.next_attempt_at,mail.id).limit(64)).all()
    for item,user in rows:
        if not is_authorized(user,item):
            changes = {'state':'CANCELLED','last_error':'ACCESS_REVOKED','destination':None,'next_attempt_at':0}
        else:
            address = notification_email(user)
            changes = ({'state':'QUEUED','destination':address,'next_attempt_at':0,'last_error':None} if address
                       else {'destination':None,'next_attempt_at':stamp + ADDRESS_RECHECK_SECONDS})
        db.execute(update(mail).where(mail.id == item.id,*waiting).values(**changes).execution_options(synchronize_session=False))
    # A just-recovered row can be leased in the same transaction. Re-read its state.
    if rows:
        db.expire_all()


def refresh_recipient_email(db,user):
    address = notification_email(user)
    pending = update(WorkflowMail).where(WorkflowMail.recipient_id == user.id,
                                        WorkflowMail.state.in_(('WAITING_EMAIL','QUEUED','RETRY')))
    if address:
        waiting = WorkflowMail.state == 'WAITING_EMAIL'
        # Keep a transport retry's existing backoff. Only a missing-address wait wakes immediately.
        pending = pending.ordered_values((WorkflowMail.next_attempt_at,case((waiting,0),else_=WorkflowMail.next_attempt_at)),
                                         (WorkflowMail.state,case((waiting,'QUEUED'),else_=WorkflowMail.state)),
                                         (WorkflowMail.destination,address))
    else:
        pending = pending.values(destination=None,next_attempt_at=0,state='WAITING_EMAIL')
    db.execute(pending.execution_options(synchronize_session=False))


def _returned_preview(rows):
    """Show several actual reasons, even if the first lines all have the same bulk note."""
    distinct = {}
    repeated = []
    without_reason = []
    for row in rows:
        if not row.get('return_requested'):
            continue
        previous = row.get('previous_decision') or {}
        # A legacy caller could mark any row for return, including a row with an approval note.
        reason = ''
        if previous.get('status') in REJECTED:
            reason = ((previous.get('reason') or '').strip()
                      or REASON_LABELS.get(previous.get('reason_code'), ''))
        if reason and reason not in distinct:
            distinct[reason] = (row, reason)
            if len(distinct) == PREVIEW_ROWS:
                break
        else:
            other = repeated if reason else without_reason
            if len(other) < PREVIEW_ROWS:
                other.append((row, reason))
    preview = []
    for row, reason in [*distinct.values(), *repeated, *without_reason][:PREVIEW_ROWS]:
        material = effective_input(row)
        preview.append({'material_code': material['material_code'],
                        'material_name': (material.get('material_name') or '')[:100],
                        'reason': reason[:PREVIEW_REASON_CHARS], 'reason_truncated': len(reason) > PREVIEW_REASON_CHARS})
    return preview


def enqueue(db,event,kind,batch,version,actor,*,reviewed_version=None,approved_count=0,rejected_count=0,
            flagged_count=0,reason='',attention_count=None,reminder_revision=None):
    audience = event.payload['audience']
    reviewed = version if reviewed_version is None else reviewed_version
    supersede_tasks(db, kind, batch.id, reviewed.id, audience)
    if not audience:
        return
    owner = db.get(User,batch.owner)
    warehouse = db.get(Warehouse,batch.warehouse)
    counts = progress(reviewed.items)
    # Previous split authorizations remain valid if a later round is returned or declined.
    previously_released = 0
    if reviewed.seq > 1:
        previously_released = db.scalar(select(func.sum(Audit.detail['released_count'].as_integer())).where(
            Audit.batch_id == batch.id, Audit.action == '退回修改', Audit.version_id != reviewed.id)) or 0
    snapshot = {'kind':kind,'plan_number':batch.number,'plan_title':batch.title,'period':batch.period,
                'warehouse_code':warehouse.code,'warehouse_name':warehouse.name,'market':market_key(warehouse.market),
                'batch_id':batch.id,'version_id':version.id,'version_no':version.seq,'state':batch.state,
                'reviewed_version_id':reviewed.id,'reviewed_version_no':reviewed.seq,
                'actor_id':actor.id,'actor_name':actor.name,'owner_name':owner.name,'occurred_at':event.created_at,
                'row_count':counts['total'],'reviewed_count':counts['reviewed'],'pending_count':counts['pending'],
                'approved_count':approved_count,'rejected_count':rejected_count,'flagged_count':flagged_count,
                'released_total':int(previously_released) + approved_count}
    if kind in ('APPROVED', 'RELEASE_RETURN') and approved_count:
        # Use the same frozen inputs as the packing list. Keep different units separate.
        amounts = quantities(effective_input(row) for row in reviewed.items if status(row) in APPROVED)
        if amounts['rows'] == approved_count:
            snapshot['release_quantities'] = amounts
    if kind in ('RESUBMITTED', *REMINDERS) and version.seq > 1:
        # Reuse the submission diff computed by the plan workflow. Count only lines in this version.
        from collections import Counter
        changes = Counter(row.get('return_response') for row in version.items)
        if None not in changes:
            snapshot['changes'] = {key: changes[key] for key in ('quantity', 'added', 'basis', 'note')}
    if reminder_revision is not None:
        snapshot['reminder_revision'] = reminder_revision
        snapshot['waiting_since'] = (version.submitted_at if version.state == 'SUBMITTED' else batch.updated_at)
        snapshot['declined_count'] = counts['rejected'] + counts['returned']
    if attention_count is not None:
        snapshot['attention_count'] = attention_count
    submitter_details = {'reason': reason}
    if kind in ('RELEASE_RETURN','RETURNED') and 'submitter' in audience.values():
        submitter_details.update(round_note=reason, returned_preview=_returned_preview(version.items))
    for user in db.scalars(select(User).where(User.id.in_(audience))):
        address = notification_email(user)
        key = hashlib.sha256(f'{event.id}/{user.id}'.encode()).hexdigest()
        payload = {**snapshot, 'recipient_name':user.name, 'recipient_policy':audience[user.id]}
        if audience[user.id] == 'submitter':
            payload.update(submitter_details)
        db.add(WorkflowMail(id=key,event_id=event.id,recipient_id=user.id,kind=kind,warehouse=warehouse.code,
                            batch_id=batch.id,version_id=version.id,destination=address,created_at=event.created_at,
                            payload=payload,
                            state='QUEUED' if address else 'WAITING_EMAIL'))
