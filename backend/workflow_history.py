"""Plan-level milestones for the version history swimlanes."""
from sqlalchemy import case, func, select

from .audit_identity import action_role, actor_display, actor_name
from .db import Audit, User, Version


MILESTONES = (
    '新建计划', '复制为新计划', '确认计划导入', '切换计算依据', '提交复审', '领取复审', '转交复审',
    '退回修改', '放行备料', '完成终审', '作废计划',
)
TEXT_DETAILS = ('reason', 'outcome', 'source_number')
NUMERIC_DETAILS = ('count', 'rows', 'warning_rows', 'approved', 'rejected', 'exception_approved',
                   'batch_approved', 'unreviewed', 'released_count', 'source_seq')
PEOPLE_AND_LINKS = ('actor_name', 'actor_role', 'from_reviewer_name', 'from_reviewer_id', 'reviewer_id', 'reviewer_name',
                    'notification_recipient', 'notification_recipient_name', 'returned_to_name', 'new_version')


def milestones(db, batch):
    versions = {v.id: v for v in db.execute(
        select(Version.id, Version.seq, Version.state).where(Version.batch_id == batch.id))}
    data = Audit.detail
    # Project the summary fields in SQL. Handoffs can contain thousands of frozen row decisions.
    ids = data['ids']
    array_length = func.json_length if db.get_bind().dialect.name == 'mysql' else func.json_array_length
    selected_count = case((func.lower(func.json_type(ids)) == 'array', array_length(ids)))
    rows = db.execute(select(
        Audit.id, Audit.action, Audit.version_id, Audit.user_id, Audit.created_at,
        *(data[key].as_string().label(key) for key in TEXT_DETAILS + PEOPLE_AND_LINKS),
        *(data[key].as_integer().label(key) for key in NUMERIC_DETAILS),
        data['progress'].label('progress'), selected_count.label('selected_count'),
    ).where(Audit.batch_id == batch.id, Audit.action.in_(MILESTONES))
       .order_by(Audit.created_at, Audit.id)).mappings().all()
    user_ids = {batch.owner}
    for row in rows:
        user_ids.update(value for key in ('user_id', 'from_reviewer_id', 'reviewer_id', 'notification_recipient')
                        if (value := row[key]) and value != 'all')
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(user_ids))).all())

    result = []
    for row in rows:
        action = row['action']
        version_id = row['version_id']
        # A void is terminal. Some legacy batch-level voids omitted the version reference.
        if not version_id and action == '作废计划' and batch.state == 'VOID':
            version_id = batch.current_id
        version = versions.get(version_id)
        if not version:
            continue
        actor_id = row['user_id'] or row['from_reviewer_id'] or ''
        if action == '领取复审':
            actor_id = actor_id or row['reviewer_id'] or ''
        actor = actor_name(action, row, names.get(actor_id))
        role_code = action_role(action, row)
        detail = {key: row[key] for key in TEXT_DETAILS + NUMERIC_DETAILS if row[key] is not None}
        event = {'id': row['id'], 'action': action, 'at': row['created_at'], 'version_id': version.id,
                 'seq': version.seq, 'actor_id': actor_id, 'actor': actor,
                 'actor_role': role_code, 'actor_display': actor_display(actor, role_code),
                 'detail': detail}
        target_id = target_name = None
        if action == '提交复审' and row['notification_recipient']:
            if row['notification_recipient'] == 'all':
                detail['notification_recipient'] = 'ALL'
            else:
                detail['notification_recipient'] = 'USER'
                target_id, target_name = row['notification_recipient'], row['notification_recipient_name']
        elif action == '转交复审':
            target_id, target_name = row['reviewer_id'], row['reviewer_name']
            if row['progress'] is not None:
                detail['progress'] = row['progress']
        elif action == '退回修改':
            target_id, target_name = batch.owner, row['returned_to_name']
            if row['selected_count'] is not None:
                detail['selected_count'] = row['selected_count']
            next_version = versions.get(row['new_version'])
            if next_version:
                detail['next_seq'] = next_version.seq
        elif action == '完成终审' and 'outcome' not in detail and version.state in ('APPROVED','REJECTED','PARTIALLY_APPROVED'):
            detail['outcome'] = version.state
        if target_id or target_name:
            target = target_name or names.get(target_id) or ''
            target_role = 'PLANNER' if action == '退回修改' else 'REVIEWER'
            event.update(target_id=target_id or '', target=target, target_role=target_role,
                         target_display=actor_display(target, target_role))
        result.append(event)
    return result
