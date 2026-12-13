export type Kind = 'SUBMITTED' | 'TRANSFERRED' | 'RETURNED' | 'CLAIMED' | 'FINALIZED' | 'REMINDER' | 'GENERAL'
export type InboxItem = {
  id: string
  version_id?: string
  batch_id: string
  warehouse: string
  warehouse_name: string
  title: string
  number: string
  state: string
  reviewer_name: string | null
  text: string
  seen: boolean
  at: string
  kind: Kind
  action: 'CLAIM' | 'REVIEW' | 'EDIT' | null
}
export type Tab = 'all' | 'unread' | 'action'
export type InboxFilters = { tab: Tab; kind: string; warehouse: string; page: number }
export type InboxPage = {
  items: InboxItem[]
  counts: Record<Tab, number>
  page: number
  size: number
  total: number
  unread_in_filter: number
  before: string
}
