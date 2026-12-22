import {getLanguage,localizedLabels,tr,type Language} from './i18n'
export type RecordedActorLabel = Partial<Record<Language,string>>

export function recordedActor(name:string|undefined, display?:RecordedActorLabel) {
  return display?.[getLanguage()] || name || tr('姓名未记录','Name not recorded')
}

export const roleNames = localizedLabels({
  PLANNER: '计划员',
  REVIEWER: '复审员',
  ADMIN: '管理员',
  REVIEW_ADMIN: '复审管理员',
})

export { canAdmin, canPlan, canReview } from './roleAccess'
