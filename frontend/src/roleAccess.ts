export function canAdmin(roles: string[]) {
  return roles.includes('ADMIN') || roles.includes('REVIEW_ADMIN')
}

export function canReview(roles: string[]) {
  return roles.includes('REVIEWER') || canAdmin(roles)
}

export function canPlan(roles: string[]) {
  return roles.includes('PLANNER') || canReview(roles)
}
