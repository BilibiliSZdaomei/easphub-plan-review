from sqlalchemy import select

from backend.audit_identity import action_role, actor_display, actor_label, actor_name
from backend.db import Audit, SessionLocal, User, audit
from test_api import clients, current


def test_roles_in_old_audits_use_the_event_not_current_permissions():
    assert action_role('提交复审', {}) == 'PLANNER'
    assert action_role('领取复审', {}) == 'REVIEWER'
    assert action_role('撤销明细操作', {'operation': '复审决定'}) == 'REVIEWER'
    assert action_role('重做明细操作', {'operation': '修改计划明细'}) == 'PLANNER'
    assert action_role('撤销明细操作', {}) is None
    assert action_role('下载文件', {}) is None
    assert action_role('创建导出', {'actor_role': 'ADMIN'}) == 'ADMIN'


def test_names_and_roles_do_not_invent_a_person_for_a_generic_account():
    assert actor_name('转交复审', {'reviewer_name': '接收人'}, None) == ''
    assert actor_name('领取复审', {'reviewer_name': '当时姓名'}, '新姓名') == '当时姓名'
    assert actor_display('复审人员','REVIEWER') == {
        'zh-CN': '账号「复审人员」（复审员）', 'en': 'Account “复审人员” (Reviewer)'}
    assert actor_label('唐熠璠 Effy', 'PLANNER') == '唐熠璠 Effy（计划员）'
    assert actor_label('', 'REVIEWER') == '姓名未记录（复审员）'
    assert actor_label('小唐', None) == '小唐'


def test_audit_snapshots_the_working_role_and_preserves_ambiguous_shared_actions(clients):
    planner, *_ = clients
    batch, version = current(planner)
    with SessionLocal.begin() as db:
        user = db.get(User, batch['owner'])
        user.name = '初始姓名'
        user.roles = ['ADMIN', 'PLANNER']
        for action in ('提交复审', '保存行复审', '创建导出'):
            audit(db, user, action, batch['warehouse'], batch['id'], version['id'], sample=True)
        user.name = '帐户新姓名'
        user.roles = ['ADMIN']
        audit(db, user, '下载文件', batch['warehouse'], batch['id'], version['id'], sample=True)
        db.flush()
        records = {e.action: e.detail for e in db.scalars(select(Audit).where(Audit.batch_id==batch['id']))
                   if e.detail.get('sample')}
    assert records['提交复审']['actor_role'] == 'PLANNER'
    assert records['保存行复审']['actor_role'] == 'REVIEWER'
    assert records['创建导出']['actor_name'] == '初始姓名'
    assert 'actor_role' not in records['创建导出']
    assert records['下载文件']['actor_role'] == 'ADMIN'
