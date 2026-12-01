export const OPEN_ORDER_REVISION = '2026-11-30'

export function usesOpenOrders(rule?: {v3_revision?: string} | null) {
  return rule?.v3_revision === OPEN_ORDER_REVISION
}
