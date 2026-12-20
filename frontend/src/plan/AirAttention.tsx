import { tr } from '../i18n'

export type AirItem = { id: string; code: string; status: '否' | '冲突' | '无数据' }
export type OpenAirItem = (id: string, ids: string[]) => void

export function AirAttention({ items, planner, busy, onOpen }: {
  items?: AirItem[]
  planner?: boolean
  busy: boolean
  onOpen: OpenAirItem
}) {
  if (!items?.length) return null
  const verify = items.filter(item => item.status === '无数据').length
  const denied = items.length - verify
  const counts = [
    denied && tr(denied + ' 行禁运或资料冲突', denied + ' restricted or conflicting'),
    verify && tr(verify + ' 行需核实空运', verify + ' to verify'),
  ].filter(Boolean).join(' · ')
  return (
    <div className="qa-attention air-attention">
      <strong>{counts}</strong>
      {planner && <p>{denied
        ? tr('建议先修改空运量或核对资料，复审时不能直接放行。', 'Check the air quantities or sources before review.')
        : tr('可继续提交，由复审员逐行核实。', 'You can submit. The reviewer will check each line.')}</p>}
      <div className="actions">
        {items.slice(0, 4).map(item =>
          <button type="button" className="text-button" key={item.id} disabled={busy}
            onClick={() => onOpen(item.id, items.map(i => i.id))}>
            {item.code} · {item.status === '无数据' ? tr('待核实', 'Check')
              : item.status === '冲突' ? tr('冲突', 'Conflict') : tr('禁运', 'Restricted')}
          </button>)}
        {items.length > 4 && <span>{tr('等 ' + items.length + ' 行', items.length + ' total')}</span>}
      </div>
    </div>
  )
}
