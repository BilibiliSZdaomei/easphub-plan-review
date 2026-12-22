"""Resolve workflow notification audiences without changing who may claim a plan."""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import object_session

from .db import Audit, Batch, User, Version
from .recipient_settings import review_recipient_accounts
from .roles import REVIEW_POOL_ROLES, has_role


def can_receive(user, warehouse, policy):
    if not user or not user.active or warehouse not in user.warehouses:
        return False
    if policy == 'review_pool':
        return not REVIEW_POOL_ROLES.isdisjoint(user.roles)
    if policy == 'reviewer':
        return has_role(user, 'REVIEWER')
    return policy == 'submitter' and has_role(user, 'PLANNER')


def prior_owners(db, batch):
    if db is None:
        return set()
    return set(db.scalars(select(Audit.detail["from_id"].as_string()).where(
        Audit.batch_id==batch.id, Audit.action=="移交计划")))


def eligible_reviewer(user, batch, *, check_previous=True):
    if not can_receive(user, batch.warehouse, 'reviewer') or user.id == batch.owner:
        return False
    return not check_previous or user.id not in prior_owners(object_session(batch) if isinstance(batch, Batch) else None, batch)


def configured_user(db, account):
    if not account:
        return None
    return db.get(User, account) or db.scalar(select(User).where(User.username == account))


def previous_returner(db, batch, version):
    if version.seq <= 1:
        return None
    previous = db.execute(select(Version.id, Version.reviewer_id).where(
        Version.batch_id == batch.id, Version.seq == version.seq - 1, Version.state.in_(('RETURNED','RELEASED_WITH_RETURNS')))).first()
    if not previous:
        return None
    reviewer_id = previous.reviewer_id or db.scalar(select(Audit.user_id).where(
        Audit.batch_id == batch.id, Audit.version_id == previous.id, Audit.action == '退回修改').limit(1))
    return db.get(User, reviewer_id) if reviewer_id else None


def pool_members(db, batch):
    users = db.execute(select(User.id, User.name, User.roles, User.active, User.warehouses)
                       .where(User.active.is_(True), User.id != batch.owner).order_by(User.name, User.id))
    prior = prior_owners(db, batch)
    return {u.id: u for u in users if u.id not in prior and can_receive(u, batch.warehouse, 'review_pool')}


def review_pool(db, batch):
    return dict.fromkeys(pool_members(db, batch), 'review_pool')


def _submission_options(db, batch, version, members):
    # Configured recipients and the last returner retain their existing priority.
    # An unconfigured review administrator can also be chosen individually.
    options = {}
    for account in review_recipient_accounts():
        person = configured_user(db, account)
        if eligible_reviewer(person, batch):
            options[person.id] = (person.name, 'reviewer')
    default = next(iter(options), 'all')
    for person in members.values():
        if has_role(person, 'REVIEW_ADMIN'):
            options.setdefault(person.id, (person.name, 'review_pool'))
    options['all'] = (None, None)
    previous = previous_returner(db, batch, version)
    if eligible_reviewer(previous, batch):
        options[previous.id] = (previous.name, 'reviewer')
        default = previous.id
    return default, options


def submission_choices(db, batch, version, *, members=None):
    if members is None:
        members = pool_members(db, batch)
    default, options = _submission_options(db, batch, version, members)
    return {'default': default, 'options': [{'value': k, 'name': v[0]} for k, v in options.items()]}


def submission_audience(db, batch, version, data):
    members = pool_members(db, batch)
    default, options = _submission_options(db, batch, version, members)
    chosen = data.get('recipient', default)
    if not isinstance(chosen, str) or chosen not in options:
        raise HTTPException(422, '所选收件人已不可用，请重新选择')
    if chosen == 'all':
        return chosen, dict.fromkeys(members, 'review_pool')
    return chosen, {chosen: options[chosen][1]}


def submission_record(db, batch, version):
    return db.execute(select(Audit.user_id, Audit.detail).where(
        Audit.batch_id == batch.id, Audit.version_id == version.id, Audit.action == '提交复审'
    ).limit(1)).first()


def claim_audience(db, batch, version, actor):
    submitted = submission_record(db, batch, version)
    if submitted and 'notification_audience' in submitted.detail:
        audience = submitted.detail['notification_audience']
        candidates = db.scalars(select(User).where(User.active.is_(True), User.id.in_(audience), User.id != actor.id))
        return {u.id: audience[u.id] for u in candidates if can_receive(u, batch.warehouse, audience[u.id])}
    # Plans submitted before recipient selection used the warehouse review pool.
    audience = review_pool(db, batch)
    audience.pop(actor.id, None)
    return audience


def result_audience(db, batch, submitted_version, *, final):
    planner = db.get(User, batch.owner)
    audience = {}
    if final:
        supervisor_account, _ = review_recipient_accounts()
        supervisor = configured_user(db, supervisor_account)
        if can_receive(supervisor, batch.warehouse, 'reviewer'):
            audience[supervisor.id] = 'reviewer'
    if can_receive(planner, batch.warehouse, 'submitter'):
        audience[planner.id] = 'submitter'
    return audience
