import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.api import app
from backend.db import Audit, Notification, NotificationEvent, SessionLocal, User, WorkflowMail
from backend.mail_delivery import still_authorized
from test_api import P, clients, current, post
from test_notification_inbox import drain
from test_review_handoff import another_reviewer
from test_workflow_outbox import apply, deliveries


def choices(client, path):
    response = client.get(P + path + '/confirmation?stage=submit')
    assert response.status_code == 200, response.text
    return response.json()['submission_recipients']


def assert_audience(batch, mail_kind, inbox_kind, expected):
    drain()
    assert set(deliveries(mail_kind)) == expected
    with SessionLocal() as db:
        users = db.scalars(select(Notification.user_id).where(
            Notification.batch_id == batch['id'], Notification.kind == inbox_kind)).all()
        assert sorted(users) == sorted(expected)


def test_named_submission_transfer_then_return_to_actual_reviewer(clients, monkeypatch):
    planner, lead, admin, spain = clients
    batch, version = current(planner)
    path = '/versions/' + version['id']
    lead_user = lead.get(P + '/me').json()['user']
    admin_user = admin.get(P + '/me').json()['user']
    monkeypatch.setenv('PLAN_REVIEW_SUPERVISOR_ACCOUNT', lead_user['username'])
    with TestClient(app) as second:
        second_id = another_reviewer(second)
        monkeypatch.setenv('PLAN_REVIEW_SECOND_REVIEWER_ACCOUNT', second_id)
        menu = choices(planner, path)
        assert menu['default'] == lead_user['id']
        assert [o['value'] for o in menu['options']] == [lead_user['id'], second_id, 'all']
        assert all(set(o) == {'value', 'name'} for o in menu['options'])
        for invalid in (None, '', [], batch['owner'], admin_user['id'], spain.get(P + '/me').json()['user']['id']):
            response = post(planner, path + '/submit', {'revision': version['revision'], 'recipient': invalid})
            assert response.status_code == 422
        assert not deliveries('SUBMITTED')
        submitted = apply(planner, path + '/submit', {'revision': version['revision'], 'recipient': second_id})
        assert_audience(batch, 'SUBMITTED', 'SUBMITTED', {second_id})
        with SessionLocal() as db:
            record = db.scalar(select(Audit).where(Audit.version_id == version['id'], Audit.action == '提交复审'))
            assert record.detail['notification_recipient'] == second_id
        # A peer can still claim. Only the person originally notified learns of this claim.
        claimed = apply(lead, path + '/claim', {'revision': submitted['revision']})
        assert_audience(batch, 'CLAIMED', 'CLAIMED', {second_id})
        handed = apply(lead, path + '/transfer', {'revision': claimed['revision'], 'reviewer_id': admin_user['id']})
        assert_audience(batch, 'TRANSFERRED', 'TRANSFERRED', {admin_user['id']})
        returned = apply(admin, path + '/return', {'revision': handed['revision']})
        assert_audience(batch, 'RETURNED', 'RETURNED', {batch['owner']})
        new_path = '/versions/' + returned['version_id']
        menu = choices(planner, new_path)
        assert [o['value'] for o in menu['options']] == [lead_user['id'], second_id, 'all', admin_user['id']]
        assert menu['default'] == admin_user['id']
        with SessionLocal.begin() as db:
            db.get(User, admin_user['id']).warehouses = []
        assert choices(planner, new_path)['default'] == lead_user['id']
        revision = planner.get(P + new_path).json()['revision']
        stale = post(planner, new_path + '/submit', {'revision': revision, 'recipient': admin_user['id']})
        assert stale.status_code == 422
        apply(planner, new_path + '/submit', {'revision': revision})
        assert set(deliveries('RESUBMITTED')) == {lead_user['id']}


@pytest.mark.parametrize('legacy', [False, True])
def test_broadcast_claim_keeps_submission_audience_and_legacy_compatibility(clients, monkeypatch, legacy):
    planner, first, _, _ = clients
    batch, version = current(planner)
    path = '/versions/' + version['id']
    first_id = first.get(P + '/me').json()['user']['id']
    monkeypatch.setenv('PLAN_REVIEW_SUPERVISOR_ACCOUNT', first_id)
    submitted = apply(planner, path + '/submit', {'revision': version['revision'], 'recipient': 'all'})
    assert_audience(batch, 'SUBMITTED', 'SUBMITTED', {first_id})
    if legacy:
        with SessionLocal.begin() as db:
            record = db.scalar(select(Audit).where(Audit.version_id == version['id'], Audit.action == '提交复审'))
            record.detail = {k: v for k, v in record.detail.items() if k not in ('notification_audience', 'notification_recipient')}
    with TestClient(app) as late_reviewer:
        late_id = another_reviewer(late_reviewer)
        apply(first, path + '/claim', {'revision': submitted['revision']})
        assert_audience(batch, 'CLAIMED', 'CLAIMED', {late_id} if legacy else set())


@pytest.mark.parametrize('outcome', ['APPROVED', 'REJECTED'])
def test_final_notifies_submitter_and_supervisor_even_when_supervisor_approved(clients, monkeypatch, outcome):
    planner, lead, _, _ = clients
    batch, version = current(planner)
    path = '/versions/' + version['id']
    lead_id = lead.get(P + '/me').json()['user']['id']
    monkeypatch.setenv('PLAN_REVIEW_SUPERVISOR_ACCOUNT', lead_id)
    submitted = apply(planner, path + '/submit', {'revision': version['revision']})
    revision = apply(lead, path + '/claim', {'revision': submitted['revision']})['revision']
    assert not deliveries('CLAIMED')
    if outcome == 'REJECTED':
        changed = apply(lead, path + '/reviews', {'revision': revision, 'ids': [version['items'][0]['id']], 'decision': 'REJECTED'})
        revision = changed['revision']
    apply(lead, path + '/finalize', {'revision': revision, 'outcome': outcome})
    assert_audience(batch, outcome, 'FINALIZED', {lead_id, batch['owner']})
    assert lead.get(P + '/notification-inbox?kind=FINALIZED').json()['total'] == 1
    with SessionLocal.begin() as db:
        mail = db.scalar(select(WorkflowMail).where(WorkflowMail.kind == outcome, WorkflowMail.recipient_id == lead_id))
        person = db.get(User, lead_id)
        assert still_authorized(person, mail)
        person.roles = ['PLANNER']
        assert not still_authorized(person, mail)


def test_supervisor_who_submitted_receives_one_result_and_cannot_self_review(clients, monkeypatch):
    planner, second, _, _ = clients
    batch, version = current(planner)
    path = '/versions/' + version['id']
    second_id = second.get(P + '/me').json()['user']['id']
    monkeypatch.setenv('PLAN_REVIEW_SUPERVISOR_ACCOUNT', batch['owner'])
    monkeypatch.setenv('PLAN_REVIEW_SECOND_REVIEWER_ACCOUNT', second_id)
    with SessionLocal.begin() as db:
        db.get(User, batch['owner']).roles = ['REVIEWER']
    menu = choices(planner, path)
    assert [o['value'] for o in menu['options']] == [second_id, 'all']
    assert menu['default'] == second_id
    submitted = apply(planner, path + '/submit', {'revision': version['revision']})
    assert post(planner, path + '/claim', {'revision': submitted['revision']}).status_code == 403
    revision = apply(second, path + '/claim', {'revision': submitted['revision']})['revision']
    apply(second, path + '/finalize', {'revision': revision})
    assert_audience(batch, 'APPROVED', 'FINALIZED', {batch['owner']})


def test_legacy_direct_notification_reaches_non_owner(clients):
    planner, _, admin, _ = clients
    batch, version = current(planner)
    admin_id = admin.get(P + '/me').json()['user']['id']
    with SessionLocal.begin() as db:
        db.add(NotificationEvent(payload={'warehouse': batch['warehouse'], 'batch_id': batch['id'],
            'owner': batch['owner'], 'version_id': version['id'], 'kind': 'TRANSFERRED',
            'text': 'Legacy transfer', 'recipient': admin_id, 'reviewers': False}))
    drain()
    with SessionLocal() as db:
        recipients = db.scalars(select(Notification.user_id).where(
            Notification.batch_id == batch['id'], Notification.text == 'Legacy transfer')).all()
        assert recipients == [admin_id]
