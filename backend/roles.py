"""Warehouse-scoped account roles, ordered by the business operations they include."""
ROLE_NAMES = {'PLANNER': '计划员', 'REVIEWER': '复审员', 'ADMIN': '管理员', 'REVIEW_ADMIN': '复审管理员'}
ROLE_PROMPT = '请选择一个角色：计划员、复审员、管理员或复审管理员'
ADMIN_ROLES = frozenset(('ADMIN', 'REVIEW_ADMIN'))
REVIEW_POOL_ROLES = frozenset(('REVIEWER', 'REVIEW_ADMIN'))
LEVEL = {'PLANNER': 1, 'REVIEWER': 2, 'ADMIN': 3, 'REVIEW_ADMIN': 3}


def has_admin_access(roles):
    return not ADMIN_ROLES.isdisjoint(roles)


def account_role(user):
    """Accept historical multi-role rows, never promoting an obsolete technical grant."""
    return max((key for key in user.roles if key in LEVEL), key=LEVEL.get, default=None)


def has_role(user, minimum):
    if minimum == 'REVIEW_ADMIN':
        return 'REVIEW_ADMIN' in user.roles
    if minimum == 'ADMIN':
        return has_admin_access(user.roles)
    return LEVEL.get(account_role(user), 0) >= LEVEL[minimum]
