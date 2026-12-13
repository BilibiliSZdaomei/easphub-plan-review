import {
  ArrowRightLeft,
  Download,
  Bookmark,
  Ellipsis,
  FileDown,
  FileSearch,
  History,
  ListChecks,
  Plus,
  SlidersHorizontal,
  Upload,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { systemText, tr } from '../i18n'
import ReviewPendingLabel from '../ReviewPendingLabel'
import type { PlanDialog } from './workflow'
import { ToolMenu } from './ToolMenu'

type Props = {
  busy: boolean
  editable: boolean
  reviewing: boolean
  showBulk: boolean
  hasRows: boolean
  exporting: 'all' | 'filtered' | null
  onCoverage: () => void
  onBulk: () => void
  onHistory: () => void
  marks: number
  onRevisit: () => void
  onLedger: () => void
  onExport: (scope: 'all' | 'filtered') => void
  open: (action: PlanDialog) => void
  children: ReactNode
}

export function PlanCommands({
  busy,
  editable,
  reviewing,
  showBulk,
  hasRows,
  exporting,
  onCoverage,
  onBulk,
  onHistory,
  marks,
  onRevisit,
  onLedger,
  onExport,
  open,
  children,
}: Props) {
  return (
    <div className="actions plan-commands">
      {editable && (
        <>
          <button
            type="button"
            className="plan-command"
            disabled={busy}
            data-usage-target="create"
            onClick={() => open('add')}
          >
            <Plus size={16} />
            {systemText('添加物料')}
          </button>
          <button
            type="button"
            className="plan-command"
            disabled={busy}
            data-usage-target="import"
            onClick={() => open('import')}
          >
            <Upload size={15} />
            {systemText('导入计划')}
          </button>
        </>
      )}
      {showBulk && (
        <button type="button" className="plan-command" disabled={busy || !hasRows} onClick={onBulk}>
          <ListChecks size={16} />
          {systemText('批量复审')}
        </button>
      )}
      <ToolMenu
        kind="actions"
        label={tr('更多操作', 'More actions')}
        disabled={busy}
        trigger={
          <ReviewPendingLabel busy={!!exporting} waiting={tr('正在导出…', 'Exporting…')}>
            <Ellipsis size={19} />
            <span>{tr('更多', 'More')}</span>
          </ReviewPendingLabel>
        }
      >
        {(close) => (
          <>
            <button
              onClick={() => {
                close()
                onLedger()
              }}
            >
              <ListChecks size={16} />
              {tr('操作记录', 'Activity history')}
            </button>
            <button
              onClick={() => {
                close()
                onRevisit()
              }}
            >
              <Bookmark size={16} />
              {tr('稍后再看', 'Revisit')} · {marks}
            </button>
            <button
              onClick={() => {
                close()
                onHistory()
              }}
            >
              <History size={16} />
              {systemText('版本记录')}
            </button>
            {reviewing && (
              <button
                data-usage-target="transfer"
                onClick={() => {
                  close()
                  open('transfer')
                }}
              >
                <ArrowRightLeft size={16} />
                {systemText('转交复审')}
              </button>
            )}
            {editable && (
              <button
                onClick={() => {
                  close()
                  open('basis')
                }}
              >
                <SlidersHorizontal size={16} />
                {systemText('更换计算依据')}
              </button>
            )}
            <button
              onClick={() => {
                close()
                onCoverage()
              }}
            >
              <FileSearch size={16} />
              {tr('缺件覆盖核对', 'Missed parts vs plan')}
            </button>
            <hr />
            <button
              disabled={!!exporting}
              data-usage-target="export"
              onClick={() => {
                close()
                onExport('all')
              }}
            >
              <Download size={16} />
              {tr('导出全部', 'Export all')}
            </button>
            <button
              disabled={!!exporting}
              data-usage-target="export"
              onClick={() => {
                close()
                onExport('filtered')
              }}
            >
              <FileDown size={16} />
              {systemText('导出筛选')}
            </button>
          </>
        )}
      </ToolMenu>
      {children}
    </div>
  )
}
