"""Names and working roles evidenced by a plan audit event."""
from .roles import ROLE_NAMES


ENGLISH_ROLES = {'PLANNER': 'Planner', 'REVIEWER': 'Reviewer', 'ADMIN': 'Administrator', 'REVIEW_ADMIN': 'Review administrator'}
PLANNER_ACTIONS = {
    '新建计划', '复制为新计划', '确认计划导入', '修改计划', '添加计划行', '删除计划行',
    '切换计算依据', '提交复审', '作废计划',
}
REVIEW_ACTIONS = {'领取复审', '转交复审', '保存行复审', '取消复审', '退回修改', '放行备料', '完成终审'}
PLANNER_EDITS = {'修改计划明细', '添加物料', '删除物料', '更换计算依据', '导入计划'}
GENERIC_NAMES = {
    '计划员', '复审人员', '复审员', '管理员', '系统管理员', '计划员 · 英国', '计划员 · 西班牙',
    '欧洲计划员', '复审管理员', 'planner', 'reviewer', 'administrator', 'review administrator', 'admin',
}


def action_role(action, detail):
    """Recover the duty of this action, or its role snapshot for shared actions."""
    saved = detail.get('actor_role')
    if isinstance(saved, str) and saved in ROLE_NAMES:
        return saved
    if action in PLANNER_ACTIONS:
        return 'PLANNER'
    if action in REVIEW_ACTIONS:
        return 'REVIEWER'
    if action in ('撤销明细操作', '重做明细操作'):
        operation = detail.get('operation')
        if operation in ('复审决定', '取消复审'):
            return 'REVIEWER'
        if isinstance(operation, str) and operation in PLANNER_EDITS:
            return 'PLANNER'
    return None


def actor_name(action, detail, account_name=None):
    """A handoff's reviewer_name identifies the recipient; a claim's identifies the actor."""
    recorded = [detail.get('actor_name')]
    if action == '转交复审':
        recorded.append(detail.get('from_reviewer_name'))
    if action == '领取复审':
        recorded.append(detail.get('reviewer_name'))
    return next((value.strip() for value in (*recorded, account_name) if isinstance(value, str) and value.strip()), '')


def role_at_write(action, detail, roles):
    duty = action_role(action, detail)
    if duty or action not in ('创建导出', '下载文件'):
        return duty
    # A shared operation has no stage-specific role. Only a single assigned role
    # at the time can supply a label; today's account grants are never a fallback.
    assigned = set(roles or ()).intersection(ROLE_NAMES)
    return assigned.pop() if len(assigned) == 1 else None


def actor_label(name, role, lang='zh-CN'):
    english = lang == 'en'
    name = name.strip() if isinstance(name, str) else ''
    if not name:
        name = 'Name not recorded' if english else '姓名未记录'
    elif name.casefold() in GENERIC_NAMES:
        name = f'Account “{name}”' if english else f'账号「{name}」'
    label = (ENGLISH_ROLES if english else ROLE_NAMES).get(role)
    if not label:
        return name
    return f'{name} ({label})' if english else f'{name}（{label}）'


def actor_display(name, role):
    return {lang: actor_label(name, role, lang) for lang in ('zh-CN', 'en')}
