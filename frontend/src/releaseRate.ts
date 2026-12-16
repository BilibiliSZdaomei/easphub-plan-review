import { getLanguage } from './i18n'

export const ratio = (released: number, known: number) => known
  ? new Intl.NumberFormat(getLanguage(), { style: 'percent', maximumFractionDigits: 1 }).format(released / known)
  : '—'
