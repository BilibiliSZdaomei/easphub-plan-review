import {
  ArrowLeft,
  CheckCheck,
  Download,
  History,
  ChevronDown,
  Copy,
  FileClock,
  FileSpreadsheet,
  RotateCcw,
  Save,
  SlidersHorizontal,
  Upload,
  X,
} from 'lucide-react'
import PageNavigator from './PageNavigator'
import { useReviewVisit, type ReviewExit } from './plan/useReviewVisit'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react'
import { api, completedStates, date, planStateLabel, waitJob } from './api'
import BasisDialog from './BasisDialog'
import ConfirmationDialog from './ConfirmationDialog'
import CopyPlan from './CopyPlan'
import { RenameButton, RenamePlan } from './workspace/RenamePlan'
import { ChangeCountry, CountryButton } from './workspace/ChangeCountry'
import { ReviewNudge } from './plan/ReviewNudge'
import DraftIssues from './DraftIssues'
import { downloadFile } from './FileDownloadLink'
import { getLanguage, systemMessage, systemText, tr } from './i18n'
import ImportPlan from './ImportPlan'
import FileJobs from './FileJobs'
import RecoverDraft from './plan/RecoverDraft'
import { periodLabel } from './periods'
import ActionDialog from './plan/ActionDialog'
import AddMaterial from './plan/AddMaterial'
import ItemDrawer from './plan/ItemDrawer'
import { planQuery, planWriter } from './plan/planClient'
import {
  capturePlanPosition,
  clearPlanPosition,
  restorePlanScroll,
  type PlanPosition,
} from './plan/planReload'
import { usePlanProjection } from './plan/usePlanProjection'
import { useQuickReview } from './plan/useQuickReview'
import { useReviewSync } from './plan/useReviewSync'
import { followsWorkflow, reviewAccess, reviewOutcome, type PlanDestination, type PlanDialog } from './plan/workflow'
import { WorkflowActions } from './plan/WorkflowActions'
import { FocusControls, usePlanFocus } from './PlanFocus'
import { planMessage } from './planMessages'
import { PlanOverviewSummary } from './PlanOverview'
import { PlanHistoryControls, useQuantityDraft, type HistoryDirection } from './PlanUndo'
import { saved as readPreference, remember } from './preferences'
import { ACTION_COLUMN, CHECK_COLUMN, appearanceKey, readAppearance, type Appearance } from './plan/columnAppearance'
import { ColumnSettings } from './plan/ColumnSettings'
import ReleasedLines from './ReleasedLines'
import ReviewLedger from './ReviewLedger'
import ReviewPendingLabel from './ReviewPendingLabel'
import { HandoffProgress, ReviewStatus, ReviewTabs } from './ReviewProgress'
import ReviewTable, { ColumnPicker, EMPTY_TABLE, TableState, TableViewControls } from './ReviewTable'
import ReviewTransfer from './ReviewTransfer'
import { canAdmin, canPlan, canReview } from './roles'
import SearchField from './SearchField'
import { usesOpenOrders } from './stockBasis'
import { signalWorkflowCompletion } from './touchFeedback'
import type { Notify } from './ActionFeedback'
import { usePlannerApproval } from './plan/usePlannerApproval'
import { Badge, Modal, Notice, Stepper } from './ui'
import { PlanLoading } from './BrandLoading'
import { playMotion } from './motion'
import { readMaterial, useReviewTiming } from './useReviewTiming'
import VersionHistory from './VersionHistory'
import WarehouseLabel from './WarehouseLabel'
import { PurposePicker, ReturnChanges } from './Workflow'
import { PlanCommands } from './plan/PlanCommands'
import { customLayout, readView, sameColumns, viewColumns, viewPreferenceKey } from './plan/tableViews'
import { PlanFilters } from './plan/PlanFilters'
import './plan/plan-workspace.css'
import './plan/review-workspace.css'
const pageCapacities = ['15', '50', '100', '300', '500', '1000', 'all']
const tableFocusTarget = '.plan-table-header'
export default function PlanView({
  batchId,
  displayControls,
  reviewNotes,
  reviewExit,
  initialVersion,
  showApproval,
  planDestination,
  restored,
  user,
  onBack,
  onUpdate,
  notify,
  onDirty,
  onOpenBatch,
  backLabel = systemText('返回计划列表'),
}: {
  displayControls: ReactNode
  reviewNotes: Map<string, string>
  reviewExit: RefObject<ReviewExit | null>
  initialVersion?: string
  showApproval: boolean
  planDestination?: PlanDestination | null
  restored?: PlanPosition | null
  backLabel?: string
  onOpenBatch: (id: string) => void
  onDirty: (v: boolean) => void
  batchId: string
  user: any
  onBack: () => void
  onUpdate: () => void
  notify: Notify
}) {
  const focus = usePlanFocus(notify, restored?.focused)
  const pendingScroll = useRef(restored?.scroll)
  const entryTarget = useRef(planDestination)
  const [q, setQ] = useState(
      restored?.q ?? (planDestination?.section === 'material' ? planDestination.code : ''),
    ),
    [filter, setFilter] = useState(restored?.filter ?? 'all'),
    [page, setPage] = useState(restored?.page ?? 1),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [issueRows, setIssueRows] = useState<any[]>([])
  const [selected, setSelected] = useState<Set<string>>(new Set()),
    [detail, setDetail] = useState<any>(null),
    [dialog, setDialog] = useState<PlanDialog>(''),
    [history, setHistory] = useState(false),
    [exporting, setExporting] = useState<'all' | 'filtered' | null>(null),
    [reviewMeta, setReviewMeta] = useState<any>({ flags: [], exception: false })
  const [resumeJob,setResumeJob]=useState<string>()
  const exportLock = useRef(false)
  const selectionRequest = useRef<AbortController | null>(null)
  useEffect(
    () => () => {
      selectionRequest.current?.abort()
      selectionRequest.current = null
    },
    [],
  )
  const [workingOn, setWorkingOn] = useState<
    'claim' | 'selection' | 'resetReview' | 'allRows' | 'save' | 'detail' | null
  >(null)
  const draft = useQuantityDraft()
  const edits = draft.edits
  // A local redo stays anchored to the saved state from which the quantities were edited.
  const [savedStepsToDraft, setSavedStepsToDraft] = useState(0)
  function clearLocalHistory() {
    draft.clear()
    setSavedStepsToDraft(0)
  }
  const [view, setView] = useState(() => readView(user.id))
  const [columnSettings, setColumnSettings] = useState(false)
  const [appearance, setAppearance] = useState(() => readAppearance(readPreference(appearanceKey(user.id))))
  function saveAppearance(next: Appearance) {
    setAppearance(next)
    remember(appearanceKey(user.id), JSON.stringify(next))
  }
  const resetDimensionsRef = useRef<(() => void) | null>(null)
  const hiddenTools = view.preset === 'custom' ? view.hiddenTools ?? [] : []
  const [infoOpen, setInfoOpen] = useState(false)
  const [ledgerOpen, setLedgerOpen] = useState(false)
  const [detailTab, setDetailTab] = useState('action')
  const detailTrigger = useRef<HTMLElement | null>(null)
  const drawerOpen = Boolean(detail)
  useLayoutEffect(() => {
    if (drawerOpen || !detailTrigger.current) return
    const trigger = detailTrigger.current
    detailTrigger.current = null
    // A decision can remove the originating row from the active filter.
    const target =
      trigger.isConnected && !trigger.matches(':disabled') && trigger.getClientRects().length
        ? trigger
        : document.querySelector<HTMLElement>(tableFocusTarget)
    target?.focus({ preventScroll: true })
    const code = target?.closest('tr')?.querySelector('.material-code-value')
    if (code)
      playMotion(code, [{ backgroundColor: 'var(--ea-selection)', color: 'var(--ea-action)' }, {}], {
        id: 'return-to-material',
        duration: 680,
        easing: 'ease-out',
      })
  }, [drawerOpen])
  const [bulkMode, setBulkMode] = useState(false)
  const [issueListOpen, setIssueListOpen] = useState(false)
  const [tableState, setTableState] = useState<TableState>(restored?.tableState ?? EMPTY_TABLE)
  const [capacity, setCapacity] = useState(() => {
    const saved = readPreference('plan-page-size-' + user.id) || ''
    return pageCapacities.includes(saved) ? saved : '15'
  })
  function changeCapacity(value: string) {
    setCapacity(value)
    setPage(1)
    remember('plan-page-size-' + user.id, value)
  }
  useEffect(() => {
    remember(viewPreferenceKey(user.id), JSON.stringify(view))
  }, [view, user.id])
  const [density, setDensity] = useState<'compact' | 'standard'>(() =>
    readPreference('plan-density-' + user.id) === 'compact' ? 'compact' : 'standard',
  )
  useEffect(() => {
    remember('plan-density-' + user.id, density)
  }, [density, user.id])
  const [queue, setQueue] = useState<string[]>([]),
    [drawerDirty, setDrawerDirty] = useState(false)
  const [pending, setPending] = useState<{ run: () => void } | null>(null)
  const lock = useRef(false)
  const pageSize = capacity === 'all' ? 10000 : Number(capacity)

  const { filterContext, tableQuery, versionQuery, filterKey, queryIdentity, table } = useMemo(
    () => planQuery({ q, filter, page, pageSize, tableState }),
    [q, filter, page, pageSize, tableState],
  )
  const {
    batch,
    unavailable,
    markUnavailable,
    setPlanTitle,
    ver,
    versionId,
    setVersionId,
    setVer,
    requestSeq,
    loadedPath,
    typedQuery,
    runSearch,
    readError,
    setReadError,
    staleRows,
    load,
    applySavedPage,
    loadRows,
  } = usePlanProjection({
    batchId,
    initialVersion,
    entryTarget,
    resume:
      !planDestination?.section &&
      !q &&
      filter === 'all' &&
      page === 1 &&
      tableState === EMPTY_TABLE &&
      canReview(user.roles)
        ? {
            identity: () => planQuery({ q, filter: 'pending', page, pageSize, tableState }).queryIdentity,
            apply: () => setFilter('pending'),
          }
        : undefined,
    userId: user.id,
    versionQuery,
    queryIdentity,
    q,
    tableState,
    page,
    setPage,
    dirty: Object.keys(edits).length > 0 || drawerDirty,
    lock,
    hasRedo: !!draft.redoHint,
    setSavedStepsToDraft,
    clearLocalHistory,
    onRoundAdvanced: () => selectVersion(),
  })
  const followCurrent = followsWorkflow(ver)
  useLayoutEffect(() => {
    if (!versionId) return
    return capturePlanPosition(user.id, batchId, {
      versionId,
      followCurrent,
      q,
      filter,
      page,
      tableState,
      focused: focus.active,
    })
  }, [user.id, batchId, versionId, followCurrent, q, filter, page, tableState, focus.active])
  useLayoutEffect(() => {
    if (!pendingScroll.current || !ver || staleRows) return
    clearPlanPosition()
    if (ver.id === restored?.versionId) restorePlanScroll(pendingScroll.current)
    else resetRoundView()
    pendingScroll.current = undefined
  }, [ver, staleRows, restored])
  usePlannerApproval(
    user.id,
    showApproval &&
      !readError &&
      ver?.state === 'APPROVED' &&
      batch?.current_id === ver.id &&
      canPlan(user.roles)
      ? batch
      : null,
    notify,
  )
  const { saveReviews: writeReviews, saveItems } = planWriter(ver, table)
  function changeTable(next: TableState) {
    if (next.filters !== tableState.filters && JSON.stringify(next.filters) !== filterKey)
      setSelected(new Set())
    setTableState(next)
    setPage(1)
  }
  function resetRoundView() {
    setBulkMode(false)
    setFilter('all')
    setQ('')
    setTableState(EMPTY_TABLE)
    setPage(1)
    setSelected(new Set())
  }
  // An omitted id asks the server which round is current, even from an old notification.
  function selectVersion(id = '') {
    if (id === ver.id) return
    proceed(() => {
      clearLocalHistory()
      clearFeedback()
      setVersionId(id)
      setVer(null)
      resetRoundView()
      setError('')
    })
  }
  const editable =
    !unavailable && ver?.state === 'DRAFT' && ver?.owner === user.id && batch?.current_id === ver?.id && canPlan(user.roles)
  const { reviewStage, canClaim, reviewing } = reviewAccess(
    unavailable ? null : ver,
    user.id,
    canReview(user.roles),
    batch?.current_id === ver?.id,
  )
  const visit = useReviewVisit(
    reviewing ? ver.id : undefined,
    {
      detail: detail?.id,
      focus: focus.active,
      query: q,
      filters: filter + filterKey,
      matches: staleRows ? undefined : ver?.total,
      bulk: dialog === 'review',
      started: ver?.summary?.reviewed === 0,
    },
    writeReviews,
    reviewExit,
  )
  const { saveReviews } = visit
  const timing = useReviewTiming(reviewing ? detail?.id : undefined)
  const returnedDraft = ver?.state === 'DRAFT' && batch?.state === 'RETURNED' && ver.id === batch.current_id

  const {
    rowFeedback,
    clearFeedback,
    quickActions,
    rejectPopover,
    editingRejection,
    pending: quickPending,
  } = useQuickReview({
    reviewNotes,
    ver,
    busy,
    lock,
    reviewing,
    versionId,
    queryIdentity,
    dialog,
    detailId: detail?.id,
    focused: focus.active,
    onQuickEnter: visit.enter,
    submit: (data) => execute(() => saveReviews(data)),
    setError,
  })
  useEffect(() => {
    const target = entryTarget.current
    if (!target || !ver) return
    if (ver.id === target.round && target.section === 'round' && target.files) setDialog('files')
    if (ver.id === target.round && target.section !== 'round') {
      if (
        target.section === 'returned' &&
        returnedDraft &&
        ver.summary.return_requested > 0 &&
        filter !== 'returned'
      ) {
        setFilter('returned')
        return
      }
      const selector =
        target.section === 'material'
          ? '.list-toolbar input'
          : target.section === 'released'
            ? '.release-banner a[download]'
            : returnedDraft
              ? tableFocusTarget
              : '.mail-return-resolved'
      const element = document.querySelector<HTMLElement>(selector)
      if (element) {
        element.focus({ preventScroll: true })
        element.scrollIntoView({ block: 'center' })
      }
    }
    entryTarget.current = null
  }, [ver, returnedDraft, filter])
  useEffect(() => {
    if (ver && filter === 'returned' && !returnedDraft) {
      setFilter('all')
      setPage(1)
      return
    }
    if (!ver || ['SUBMITTED', 'IN_REVIEW'].includes(ver.state)) return
    const [key, stage] = filter.split('/')
    if (stage || key === 'pending' || key === 'reviewed') {
      setFilter(stage ? key : 'all')
      setPage(1)
    }
  }, [ver?.state, returnedDraft, filter])
  const enteredReview = useRef('')
  useEffect(() => {
    if (!reviewing || !ver || enteredReview.current === ver.id) return
    enteredReview.current = ver.id
    if (
      !planDestination?.section &&
      !q &&
      filter === 'all' &&
      ver.summary.reviewed > 0 &&
      ver.summary.reviewed < ver.summary.total
    ) {
      setFilter('pending')
      setPage(1)
      setSelected(new Set())
    }
  }, [reviewing, ver?.id])
  const dirty = Object.keys(edits).length > 0
  const [stoppedWithEdits, setStoppedWithEdits] = useState(false)
  const unsaved = dirty || drawerDirty || quickPending || stoppedWithEdits
  useEffect(() => {
    if (!editable || !dirty) return
    function saveShortcut(event: KeyboardEvent) {
      if (
        event.defaultPrevented ||
        event.isComposing ||
        event.altKey ||
        event.shiftKey ||
        (!event.ctrlKey && !event.metaKey) ||
        event.key.toLowerCase() !== 's'
      )
        return
      if (document.querySelector('dialog[open],[role="dialog"],.ea-sidebar-open')) return
      event.preventDefault()
      if (!event.repeat && !busy && !lock.current)
        document.querySelector<HTMLButtonElement>('.plan-view .save-bar .primary')?.click()
    }
    window.addEventListener('keydown', saveShortcut)
    return () => window.removeEventListener('keydown', saveShortcut)
  }, [editable, dirty, busy])

  useReviewSync(
    unavailable ? null : ver,
    !staleRows && !busy && !unsaved && !detail && !dialog && !history && !ledgerOpen && !pending,
    lock,
    queryIdentity,
    async (id, signal) => {
      if (id !== ver.id) selectVersion()
      else await load(id, true, undefined, signal)
    },
    markUnavailable,
  )
  useEffect(() => {
    if (!unavailable) return
    // The drawer resets its dirty flag on unmount. Keep the warning after
    // removing the editor, without retaining its contents in the page.
    setStoppedWithEdits(unsaved)
    onUpdate()
  }, [unavailable])
  useEffect(() => {
    onDirty(unsaved)
    return () => onDirty(false)
  }, [unsaved])
  async function execute(fn: () => Promise<any>, message?: string, direction?: HistoryDirection) {
    if (lock.current) throw new Error(systemText('操作正在处理'))
    lock.current = true
    setBusy(true)
    setError('')
    setIssueRows([])
    setIssueListOpen(false)
    try {
      const result = await fn()
      if (result.version_id && result.version_id !== ver.id) resetRoundView()
      if (message) notify(message)
      const move = direction ? { direction, from: ver.revision, to: result.revision } : undefined
      if (
        Array.isArray(result.table?.items) &&
        result.table.id === ver.id &&
        result.table.batch_current_id === ver.id &&
        ((editable && result.table.state === 'DRAFT') ||
          (reviewing && result.table.reviewer_id === user.id)) &&
        loadedPath.current === ver.id + queryIdentity &&
        result.table.revision === result.revision
      ) {
        applySavedPage(result.table, result.priorRevision, result.affectedIds)
      } else {
        await load(result?.version_id || ver.id, true, move)
        onUpdate()
      }
      return result
    } catch (e: any) {
      // A failed drawer save must not silently adopt the other tab's revision.
      // Otherwise a second click could overwrite its changes with the old form.
      const keepEditor = dirty || detail || dialog
      if (e.status === 409 && keepEditor)
        setReadError(
          tr('保存冲突，当前编辑已保留。', 'Save conflict. Your edits are still here. ') + e.message,
        )
      else setError(e.message)
      setIssueRows(e.detail?.issues || [])
      if (!keepEditor && [403, 404, 409].includes(e.status)) {
        await load(ver.id)
        onUpdate()
      }
      throw e
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  async function save() {
    setWorkingOn('save')
    setReadError('')
    const changes = Object.entries(edits).map(([id, values]) => ({ id, values }))
    try {
      await execute(() => saveItems(changes), systemText('修改已保存'))
      clearLocalHistory()
    } finally {
      setWorkingOn(null)
    }
  }
  function setNumber(id: string, key: string, value: string) {
    const original = ver.items.find((item: any) => item.id === id)?.input[key]
    const baseline = String(original ?? '')
    if ((edits[id]?.[key] ?? baseline) === value) return
    if (savedStepsToDraft) clearLocalHistory()
    draft.change(id, key, value, baseline)
  }
  const localUndo = editable ? draft.undoHint : null
  const localRedo = editable && savedStepsToDraft === 0 ? draft.redoHint : null
  const undoHint = localUndo || (!dirty ? ver?.undo : null)
  const redoHint = localRedo || (!dirty && !localUndo ? ver?.redo : null)
  const historyLocked =
    busy || history || ledgerOpen || !!dialog || !!detail || drawerDirty || !!pending || editingRejection
  async function replayLatest(direction: HistoryDirection) {
    if (lock.current || historyLocked || (!editable && !reviewing)) return
    const local = direction === 'undo' ? localUndo : localRedo
    if (local) {
      draft.replay(direction)
      return
    }
    const hint = direction === 'undo' ? undoHint : redoHint
    if (dirty || !hint) return
    const message =
      (direction === 'undo' ? systemText('已撤销') : systemText('已重做')) + systemText(hint.label)
    try {
      const result = await execute(
        () => api(`/versions/${ver.id}/${direction}`, { revision: ver.revision }),
        message,
        direction,
      )
      visit.history(direction)
      setSelected(new Set<string>(result.affected_ids))
    } catch {
      /* execute shows permission and revision conflicts. */
    }
  }
  function proceed(action: () => void) {
    if (lock.current) return
    if (dirty) setPending({ run: action })
    else action()
  }
  async function resume(saveFirst: boolean) {
    const action = pending?.run
    if (!action || lock.current) return
    if (saveFirst) {
      try {
        await save()
      } catch {
        return
      }
    } else clearLocalHistory()
    setPending(null)
    action()
  }
  async function openDetail(row: any, trigger: HTMLElement) {
    setWorkingOn('detail')
    setBusy(true)
    setError('')
    try {
      const [result, current] = await Promise.all([filteredIds(), readMaterial(ver.id, row.id)])
      detailTrigger.current = trigger
      setQueue(result.ids.includes(row.id) ? result.ids : [row.id])
      setDrawerDirty(false)
      setDetail(current)
    } catch (e: any) {
      setError(e.message)
    } finally {
      setWorkingOn(null)
      setBusy(false)
    }
  }
  function filteredIds(signal?: AbortSignal) {
    const ids: string[] = ver.page_ids ?? ver.items.map((row: any) => row.id)
    if (!staleRows && ids.length === ver.total) return Promise.resolve({ ids })
    return api(
      '/versions/' + ver.id + '/selection' + tableQuery,
      tableState.filters,
      'POST',
      undefined,
      signal,
    )
  }

  // Both reads belong to the current selection. Cancel releases the controls
  // immediately, even if the server hasn't finished computing the old result.
  function finishSelectionRead() {
    selectionRequest.current = null
    setWorkingOn(null)
    setBusy(false)
  }
  function clearSelection() {
    if (selectionRequest.current) {
      selectionRequest.current.abort()
      finishSelectionRead()
    }
    setSelected(new Set())
    setBulkMode(false)
  }
  async function readSelection(kind: 'allRows' | 'selection' | 'resetReview') {
    if (busy || selectionRequest.current || staleRows) return
    const request = new AbortController()
    selectionRequest.current = request
    const { signal } = request
    const seq = requestSeq.current
    setWorkingOn(kind)
    setBusy(true)
    setError('')
    try {
      if (kind === 'allRows') {
        const result = await filteredIds(signal)
        if (!signal.aborted && seq === requestSeq.current) setSelected(new Set(result.ids))
        return
      }
      const ids = [...selected]
      const resetting = kind === 'resetReview'
      const meta = await api(
        '/versions/' + ver.id + '/review-summary',
        resetting ? { ids, decision: 'RESET' } : { ids, only_pending: true },
        'POST',
        undefined,
        signal,
      )
      if (signal.aborted || seq !== requestSeq.current) return
      if (meta.revision !== ver.revision)
        throw new Error(tr('版本已更新，请刷新后再选', 'Refresh this version and reselect the lines.'))
      if (resetting && !meta.reviewed) {
        notify(tr('所选行均为待审，无需取消复审', 'All selected rows are already pending.'))
        return
      }
      if (!resetting && !meta.count) {
        notify(
          tr('所选行已审。如需重审，请点「取消复审」。', 'Already reviewed. Choose “Reopen for review” to start over.'),
        )
        return
      }
      setReviewMeta({ ...meta, ids })
      setDialog(resetting ? 'resetReview' : 'review')
    } catch (e: any) {
      if (!signal.aborted && seq === requestSeq.current) setError(e.message)
    } finally {
      if (selectionRequest.current === request) finishSelectionRead()
    }
  }
  async function openIssue(id: string, ids: string[]) {
    const trigger = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const item = await readMaterial(ver.id, id)
    detailTrigger.current =
      trigger === document.body ? document.querySelector<HTMLElement>(tableFocusTarget) : trigger
    setDialog('')
    setQueue(ids)
    setDrawerDirty(false)
    setDetail(item)
  }
  async function takeReview() {
    if (busy || lock.current) return
    setWorkingOn('claim')
    try {
      await execute(
        () => api('/versions/' + ver.id + '/claim', { revision: ver.revision }),
        systemText('已领取复审'),
      )
      signalWorkflowCompletion(user.id)
    } catch {
      /* execute displays the error */
    } finally {
      setWorkingOn(null)
    }
  }
  async function transferReview(reviewerId: string) {
    await execute(
      () => api('/versions/' + ver.id + '/transfer', { revision: ver.revision, reviewer_id: reviewerId }),
      systemText('复审已转交'),
    )
    signalWorkflowCompletion(user.id)
    setSelected(new Set())
    setDialog('')
  }
  const position = detail ? queue.indexOf(detail.id) : -1
  function closeDetail() {
    setDetail(null)
    setDetailTab('action')
    setQueue([])
    setDrawerDirty(false)
  }
  async function advance(target: number) {
    const item = await readMaterial(ver.id, queue[target])
    setDrawerDirty(false)
    setDetail(item)
  }
  async function finishItem(values: any, next: boolean, review: boolean) {
    const clock = review ? timing.current : null
    const interaction = { mode: 'detail', active_ms: clock?.snapshot(), load_ms: detail.requestMs }
    // The next row is independent of this save. Switch only when this decision has been accepted.
    const readingNext =
      next && position + 1 < queue.length ? readMaterial(ver.id, queue[position + 1]).catch(() => null) : null
    try {
      if (review) {
        const result = await execute(() =>
          saveReviews({ revision: ver.revision, ids: [detail.id], ...values, interaction }),
        )
        if (result.skipped?.length) throw new Error(result.skipped[0].reason)
        notify(result.exception_count ? systemText('已保存为例外批准') : systemText('复审决定已保存'))
      } else {
        const { reference, ...plan } = values
        const changed = Object.fromEntries(
          Object.entries(plan).filter(
            ([field, value]) => String(value ?? '') !== String(detail.input[field] ?? ''),
          ),
        )
        if (Object.keys(changed).length || Object.keys(reference || {}).length)
          await execute(
            () => saveItems([{ id: detail.id, values: changed, reference }]),
            systemText('修改已保存'),
          )
      }
    } catch (error) {
      clock?.resume()
      throw error
    }
    const successor = await readingNext
    if (successor) {
      setDrawerDirty(false)
      setDetail(successor)
    } else {
      closeDetail()
      if (readingNext)
        setError(
          tr(
            '当前行已处理，下一条加载失败，请从列表继续。',
            'This line is complete. The next line could not load. Continue from the list.',
          ),
        )
    }
  }
  async function doExport(scope: 'all' | 'filtered') {
    if (exportLock.current) return
    exportLock.current = true
    setExporting(scope)
    setError('')
    try {
      const j = await api('/exports', {
        version_id: ver.id,
        scope,
        lang: getLanguage(),
        q,
        filter,
        column_filters: tableState.filters,
        sort_key: tableState.sortKey,
        sort_direction: tableState.sortDirection,
      })
      const done = await waitJob(j.id, undefined, 'export')
      await downloadFile(done.download_url, done.filename)
      notify(systemText('结果文件已生成'))
    } catch (e: any) {
      setError(e.message)
    } finally {
      exportLock.current = false
      setExporting(null)
    }
  }
  async function confirmAction(values: any) {
    let path = '',
      body: any = { revision: ver.revision, ...values }
    let method = 'POST'
    if (dialog === 'reason') {
      body.changes = [...selected].map((id) => ({ id, values }))
    } else if (dialog === 'delete') {
      path = `/versions/${ver.id}/items`
      body.ids = [...selected]
      method = 'DELETE'
    } else if (dialog === 'void') path = `/batches/${batch.id}/void`
    else if (dialog === 'resetReview') {
      body = { ids: reviewMeta.ids, revision: reviewMeta.revision, decision: 'RESET' }
    } else if (dialog === 'review') {
      body.ids = reviewMeta.ids
      body.revision = reviewMeta.revision
      body.only_pending = true
      body.interaction = { mode: 'bulk' }
    } else if (dialog === 'return' && splitReady) {
      path = `/versions/${ver.id}/return`
      body.mode = 'release_approved'
    } else if (dialog === 'rejectPlan') path = `/versions/${ver.id}/finalize`
    else path = `/versions/${ver.id}/${dialog}`
    const r = await execute(() =>
      dialog === 'review' || dialog === 'resetReview'
        ? saveReviews(body)
        : dialog === 'reason'
          ? saveItems(body.changes)
          : ['finalize', 'rejectPlan', 'return'].includes(dialog)
            ? visit.transition(api(path, body, method))
            : api(path, body, method),
    )
    setDialog('')
    setSelected(new Set())
    if (['submit', 'finalize', 'rejectPlan', 'return'].includes(dialog)) signalWorkflowCompletion(user.id)
    if (dialog === 'resetReview') {
      setBulkMode(false)
      notify(tr(`已将 ${r.count} 行恢复为待审`, `Reopened ${r.count} ${r.count === 1 ? 'row' : 'rows'} for review`))
    } else if (dialog === 'review') {
      setBulkMode(false)
      const result = [tr(`已保存 ${r.count} 行复审决定`, `Saved decisions for ${r.count} rows`)]
      if (r.exception_count)
        result.push(tr(`例外批准 ${r.exception_count} 行`, `${r.exception_count} approved by exception`))
      if (r.preserved) result.push(tr(`已有决定 ${r.preserved} 行`, `${r.preserved} existing decisions kept`))
      if (r.skipped?.length) {
        result.push(
          tr(`需单独处理 ${r.skipped.length} 行`, `${r.skipped.length} rows require individual review`),
        )
        setIssueRows(r.skipped.map((item: any) => ({ ...item, message: item.reason })))
      }
      notify(result.join(' · '))
    } else if (dialog === 'finalize' && r.state === 'APPROVED') {
      notify(systemText('已整单通过'), 'success', { side: 'reviewer', planTitle: batch.title })
    } else if (dialog === 'return' && r.released_count) {
      notify(
        tr(
          `已放行 ${r.released_count} 行，退回 ${r.returned_count} 行`,
          `Released ${r.released_count} lines, returned ${r.returned_count}`,
        ),
      )
    } else
      notify(
        (
          {
            submit: systemText('已提交复审'),
            rejectPlan: systemText('已整单不批准'),
            return: systemText('已退回并生成新草稿'),
            reason: systemText('说明已保存'),
            delete: systemText('已移除所选计划行'),
            void: systemText('计划已作废'),
          } as any
        )[dialog] || systemText('复审决定已保存'),
      )
  }
  const currentOpen = !!ver && usesOpenOrders(ver.rule)
  const stage = editable ? 'plan' : reviewStage ? 'review' : ''
  const scopedColumns = useMemo(
    () =>
      (ver?.columns || []).map((c: any) =>
        ver.seq > 1 && c.key === 'sea_plan_qty' ? { ...c, label: '原海运计划', english: 'Original sea plan' } :
        ver.seq > 1 && c.key === 'air_plan_qty' ? { ...c, label: '原空运计划', english: 'Original air plan' } :
        currentOpen && !c.sheet && c.key === 'pipeline_days' ? { ...c, label: '未清周转（天）' } : c,
      ),
    [ver?.columns, currentOpen, ver?.seq],
  )
  const viewKeys = useMemo(
    () =>
      viewColumns(view, scopedColumns, currentOpen ? 'open_order_net_qty' : 'net_supply_before_plan', stage, ver?.seq > 1),
    [view, scopedColumns, currentOpen, stage, ver?.seq],
  )
  function customColumns(columns: string[], hidden: string[], dragged = false) {
    const order = view.preset === 'custom' ? view.order ?? viewKeys : viewKeys
    const next = customLayout(order, columns, hidden, dragged)
    if (sameColumns(next.columns, viewKeys) && sameColumns(hidden, hiddenTools)) return
    if (!columns.length || (hidden.includes(CHECK_COLUMN) && !hiddenTools.includes(CHECK_COLUMN))) clearSelection()
    setView(next)
  }
  if (unavailable)
    return (
      <>
        <Notice message={tr(
          '这份计划已移入回收站或你已无权查看，已停止办理。',
          'This plan was removed or you no longer have access. Work on this plan has stopped.',
        )} />
        {unsaved && <Notice message={tr('刚才的修改未保存到计划中。恢复办理后，请重新核对。', 'Your last edits were not saved. Check them again if work resumes.')} />}
        <button className="secondary" onClick={() => {
          if (!unsaved || window.confirm(tr('刚才的修改未保存，确定返回？', 'Your edits were not saved. Go back?'))) onBack()
        }}>{backLabel}</button>
      </>
    )
  if (!ver || !batch)
    return readError || error ? (
      <>
        <button className="text-button" onClick={onBack}>
          {backLabel}
        </button>
        <Notice message={readError || error} tone="error" />
        <button
          className="secondary"
          onClick={() => {
            setError('')
            load()
          }}
        >
          {systemText('重新读取')}
        </button>
      </>
    ) : (
      <PlanLoading />
    )
  const recent =
    reviewing &&
    rowFeedback &&
    rowFeedback.stage !== 'saving' &&
    (rowFeedback.stage === 'error' || rowFeedback.revision === ver.revision)
      ? rowFeedback
      : null
  // With the default review order, a saved row moves below all pending rows.
  const showReceipt =
    recent &&
    (recent.stage === 'error' ||
      !tableState.sortKey ||
      !ver.items.some((item: any) => item.id === recent.id && item.decision))
  const counts = ver.summary
  const renameButton = batch.can_rename && (editable || canAdmin(user.roles)) && (
    <RenameButton plan={batch} disabled={busy || staleRows} open={() => setDialog('rename')} />
  )
  const countryButton = batch.can_change_country && ver.id === batch.current_id && (
    <CountryButton plan={batch} disabled={busy || staleRows} open={() => proceed(() => setDialog('country'))} />
  )
  const feedbackCount = ver.feedback_counts?.history ?? 0
  const showReturned = returnedDraft && counts.return_requested > 0
  const outcome = reviewOutcome(counts)
  const { rejectedCount, approvedCount, splitReady, progress } = outcome
  const selecting = (editable || reviewing) && (selected.size > 0 || (reviewing && bulkMode))
  const workflowButtons = (
    <WorkflowActions
      editable={editable}
      reviewing={reviewing}
      canClaim={canClaim}
      busy={busy}
      claiming={workingOn === 'claim'}
      outcome={outcome}
      claim={takeReview}
      open={(action) => (action === 'submit' ? proceed(() => setDialog(action)) : setDialog(action))}
    />
  )
  const planCommands = (
    <PlanCommands
      busy={busy}
      editable={editable}
      exporting={exporting}
      onHistory={() => setHistory(true)}
      onLedger={() => setLedgerOpen(true)}
      onExport={(scope) => proceed(() => doExport(scope))}
      open={(action) => proceed(() => setDialog(action))}
    >
      {workflowButtons}
    </PlanCommands>
  )
  const basis = (
    <div className="basis-line">
      <span>
        <span className="live-dot" /> {ver.rule.name}
      </span>
      <span>
        <DatabaseIcon />{' '}
        {ver.snapshot ? (
          <>
            {ver.snapshot.name}
            <small>
              {systemText('数据日期')} {ver.snapshot.as_of}
              {counts.plan_reference ? ' · ' + counts.plan_reference + systemText(' 行已维护') : ''}
            </small>
          </>
        ) : counts.plan_reference ? (
          systemText('本计划基础数据')
        ) : counts.total ? (
          systemText('待补基础数据')
        ) : (
          systemText('待导入计划')
        )}
      </span>
      {editable && (
        <button className="text-button" disabled={busy} onClick={() => proceed(() => setDialog('basis'))}>
          {ver.latest_rule_id !== ver.rule.id
            ? systemText('更换计算依据')
            : ver.snapshot
              ? systemText('更换仓库数据')
              : systemText('使用仓库数据')}
          <SlidersHorizontal size={13} />
        </button>
      )}
      <span className="spacer" />
      {!reviewStage && (
        <span>
          {ver.id === batch.current_id
            ? systemText('已保存 ') + date(batch.updated_at)
            : systemText('历史版本 · 只读')}
        </span>
      )}
    </div>
  )
  const summary = (
    <PlanOverviewSummary
      key={'PlanOverviewSummary:' + ver.id}
      version={ver.id}
      revision={ver.revision}
      state={ver.state}
      dirty={Object.keys(edits).length > 0}
    />
  )
  const tabs = [
    ['all', systemText('全部'), counts.total],
    ...(showReturned ? [['returned', systemText('需修改'), counts.return_requested]] : []),
    ...(feedbackCount > 0 ? [['feedback', tr('有历史意见', 'Prior feedback'), feedbackCount]] : []),
    ...(counts.return_marked > 0 ? [['return_marked', systemText('退回修改'), counts.return_marked]] : []),
    ...(reviewStage || counts.rejected > 0 ? [['rejected', systemText('不批准'), counts.rejected || 0]] : []),
    ['attention', systemText('需关注'), counts.attention],
    ...(['V3', 'V4'].includes(ver.rule?.model)
      ? [['turnover', systemText('周转预警'), counts.turnover || 0]]
      : []),
    ...(['V2', 'V3', 'V4'].includes(ver.rule?.model)
      ? [['delay', systemText('建议延迟'), counts.delay || 0]]
      : []),
    ['WITHIN', systemText('合理'), counts.WITHIN],
    ['BELOW', systemText('偏少'), counts.BELOW],
    ['ABOVE', systemText('偏多'), counts.ABOVE],
    ...(usesOpenOrders(ver.rule) ? [['VERIFY', systemText('待核实'), counts.VERIFY || 0]] : []),
    ['MANUAL', systemText('人工判断'), counts.MANUAL],
    ['EXEMPT', systemText('免数量审核'), counts.EXEMPT],
    [
      reviewStage ? 'pending' : 'unexplained',
      reviewStage ? systemText('未复审') : tr('填写提醒', 'Input reminders'),
      reviewStage ? counts.total - counts.reviewed : counts.unexplained,
    ],
  ]
  function chooseFilter(key: string) {
    proceed(() => {
      setFilter(key)
      setPage(1)
      clearSelection()
    })
  }
  const search = (
    <SearchField
      label={systemText('搜索物料号或名称')}
      value={q}
      disabled={busy}
      onEnter={() => runSearch.current?.()}
      onChange={(value, typing) =>
        proceed(() => {
          setBulkMode(false)
          typedQuery.current = typing ? value : ''
          setQ(value)
          setPage(1)
          setSelected(new Set())
        })
      }
    />
  )
  const viewControls = (
    <TableViewControls
      expanded={reviewStage}
      preset={view.preset}
      hasCustom={view.columns.length > 0 || !!view.hiddenTools}
      onChange={(preset) => {
        if (preset === 'custom' && (!view.columns.length || view.hiddenTools?.includes(CHECK_COLUMN))) clearSelection()
        setView({ ...view, preset })
      }}
      density={density}
      onDensityChange={setDensity}
      disabled={busy}
    >
      <ColumnPicker disabled={busy} onOpen={() => setColumnSettings(true)} />
    </TableViewControls>
  )
  const tableTools = (
    <>
      {(editable || reviewing) && (
        <PlanHistoryControls
          undo={undoHint}
          redo={redoHint}
          disabled={historyLocked}
          onAction={replayLatest}
        />
      )}
      {focus.active && displayControls}
      <FocusControls focus={focus} />
    </>
  )
  const selectionBar = selecting && (
    <div className="selection-bar" inert={staleRows}>
      <strong>
        {selected.size
          ? tr(`已选 ${selected.size} 行`, `${selected.size} selected`)
          : systemText('勾选要复审的物料')}
      </strong>
      <button
        className="text-button"
        disabled={busy || !ver.total}
        aria-busy={workingOn === 'allRows' || undefined}
        onClick={() => readSelection('allRows')}
      >
        <ReviewPendingLabel busy={workingOn === 'allRows'} waiting={tr('正在选择…', 'Selecting…')}>
          {tr(`全选筛选结果 (${ver.total})`, `Select all matches (${ver.total})`)}
        </ReviewPendingLabel>
      </button>
      <span className="spacer" />
      {editable && (
        <>
          <button disabled={busy} onClick={() => proceed(() => setDialog('reason'))}>
            {systemText('批量填写说明')}
          </button>
          <button disabled={busy} onClick={() => proceed(() => setDialog('delete'))}>
            {systemText('移除')}
          </button>
        </>
      )}
      {reviewing && (
        <button
          className="reset-review"
          disabled={busy || !selected.size}
          aria-busy={workingOn === 'resetReview' || undefined}
          onClick={() => readSelection('resetReview')}
        >
          <ReviewPendingLabel busy={workingOn === 'resetReview'} waiting={systemText('正在读取…')}>
            <RotateCcw size={14} aria-hidden="true" />
            {systemText('取消复审')}
          </ReviewPendingLabel>
        </button>
      )}
      {reviewing && (
        <button
          disabled={busy || !selected.size}
          aria-busy={workingOn === 'selection' || undefined}
          onClick={() => readSelection('selection')}
        >
          <ReviewPendingLabel busy={workingOn === 'selection'} waiting={systemText('正在读取…')}>
            {systemText('复审所选')}
          </ReviewPendingLabel>
        </button>
      )}
      <button title={systemText('取消选择')} aria-label={systemText('取消选择')} onClick={clearSelection}>
        <X size={15} />
      </button>
    </div>
  )

  return (
    <div
      className={'plan-view' + (reviewStage ? ' review-workspace' : '') + (focus.active ? ' is-focused' : '')}
    >
      {columnSettings && (
        <ColumnSettings
          columns={scopedColumns}
          visible={viewKeys}
          hiddenTools={hiddenTools}
          essentials={viewColumns({ preset: 'quick', columns: [] }, scopedColumns, '', stage, ver.seq > 1)}
          selectable={editable || reviewing}
          actionRail={reviewing && !!quickActions}
          appearance={appearance}
          busy={busy}
          onClose={() => setColumnSettings(false)}
          onApply={({ next, keys, hiddenTools: hidden, resetView, dimensions }) => {
            if (dimensions) resetDimensionsRef.current?.()
            if (resetView) setView({ preset: 'quick', columns: [] })
            else customColumns(keys, hidden)
            saveAppearance(next)
            setColumnSettings(false)
          }}
        />
      )}
      {!focus.active &&
        (reviewStage ? (
          <>
            <button className="back-link" disabled={busy} onClick={() => proceed(onBack)}>
              <ArrowLeft size={15} />
              {systemText(backLabel)}
            </button>
            <div className="page-heading plan-heading">
              <div>
                <div className="heading-inline">
                  <h1 title={batch.title}>{batch.title}</h1>
                  {renameButton}
                  <Badge
                    value={ver.state}
                    label={reviewStage && !ver.reviewer_id ? systemText('待领取') : planStateLabel(ver.state)}
                  />
                </div>
                <p>
                  <WarehouseLabel code={batch.warehouse} name={batch.warehouse_name} />
                  {countryButton}
                  <span className="separator">/</span>
                  {batch.number}
                  <span className="separator">/</span>
                  {tr(`第 ${ver.seq} 版`, `Version ${ver.seq}`)}
                  <span className="separator">/</span>
                  {batch.owner_name}
                  <span className="separator">/</span>
                  {periodLabel(batch.period, batch.period_info?.label)}
                  {ver.reviewer_name && (
                    <>
                      <span className="separator">/</span>
                      {systemText('复审人 ·')} {ver.reviewer_name}
                    </>
                  )}
                </p>
              </div>
              <div className="actions">
                <button className="secondary" onClick={() => setHistory(true)} disabled={busy}>
                  <History size={16} />
                  {systemText('版本记录')}
                </button>
                <button
                  className="secondary"
                  data-usage-target="export"
                  onClick={() => proceed(() => doExport('all'))}
                  disabled={!!exporting || busy}
                  aria-busy={exporting === 'all' || undefined}
                >
                  <ReviewPendingLabel busy={exporting === 'all'} waiting={tr('正在导出…', 'Exporting…')}>
                    <Download size={16} />
                    {systemText('导出')}
                  </ReviewPendingLabel>
                </button>
                {workflowButtons}
              </div>
            </div>
            {ver.id === batch.current_id && batch.state !== 'VOID' && (
              <Stepper
                current={
                  completedStates.includes(ver.state) ? 4 : ver.state === 'DRAFT' ? (counts.total ? 2 : 1) : 3
                }
              />
            )}
          </>
        ) : (
          <>
            <div className="page-heading plan-heading">
              <div className="plan-identity">
                <button
                  className="icon-button plan-back"
                  type="button"
                  title={systemText(backLabel)}
                  aria-label={systemText(backLabel)}
                  disabled={busy}
                  onClick={() => proceed(onBack)}
                >
                  <ArrowLeft size={18} />
                </button>
                <div className="plan-identity-copy">
                  <div className="heading-inline">
                    <h1 title={batch.title}>{batch.title}</h1>
                    {renameButton}
                    <Badge value={ver.state} label={planStateLabel(ver.state)} />
                  </div>

                  <div className="plan-subtitle">
                    <WarehouseLabel code={batch.warehouse} name={batch.warehouse_name} />
                    {countryButton}
                    <span>{periodLabel(batch.period, batch.period_info?.label)}</span>
                    <span>{tr(`第 ${ver.seq} 版`, `Version ${ver.seq}`)}</span>
                    <button
                      type="button"
                      className="plan-info-toggle"
                      aria-expanded={infoOpen}
                      aria-controls="plan-info"
                      onClick={() => setInfoOpen((v) => !v)}
                    >
                      {tr('计划详情', 'Plan details')}
                      <ChevronDown size={14} />
                    </button>
                  </div>
                </div>
              </div>
              {planCommands}
            </div>
            {infoOpen && (
              <section id="plan-info" className="plan-info">
                {ver.id === batch.current_id && batch.state !== 'VOID' && (
                  <Stepper
                    current={
                      completedStates.includes(ver.state)
                        ? 4
                        : ver.state === 'DRAFT'
                          ? counts.total
                            ? 2
                            : 1
                          : 3
                    }
                  />
                )}

                <div className="plan-attributes">
                  <span>{batch.number}</span>
                  <span>
                    {tr('计划员', 'Planner')} · {batch.owner_name}
                  </span>
                  {ver.reviewer_name && (
                    <span>
                      {systemText('复审人 ·')} {ver.reviewer_name}
                    </span>
                  )}
                </div>
                {basis}
                {summary}
              </section>
            )}
          </>
        ))}
      {ver.state === 'REJECTED' && (
        <Notice
          tone="info"
          message={tr(
            `本版已整单不批准，全部 ${counts.total} 行均不执行。明细保留各行复审意见。`,
            `This plan was rejected in full. None of its ${counts.total} rows will proceed. Individual decisions are retained below.`,
          )}
        />
      )}
      {ver.state === 'PARTIALLY_APPROVED' && (
        <Notice tone="info" message={systemText('本版已按旧规则结案。明细保留当时的逐行复审意见。')} />
      )}
      {planDestination?.section === 'returned' && planDestination.round === ver.id && !returnedDraft && (
        <div className="mail-return-resolved" tabIndex={-1}>
          <Notice
            message={tr(
              '这轮退回已处理，下面显示该版本的最新状态。',
              'This return has already been processed. The status below is up to date for this version.',
            )}
          />
        </div>
      )}
      {batch.released_count > 0 && (
        <ReleasedLines
          onOrdersChanged={onUpdate}
          key={'ReleasedLines:' + ver.id}
          batch={batch}
          revise={
            editable
              ? () =>
                  proceed(() => {
                    setFilter('returned')
                    setTableState(EMPTY_TABLE)
                    setQ('')
                    setPage(1)
                    setSelected(new Set())
                    document.querySelector('.plan-table-panel')?.scrollIntoView({ block: 'start' })
                  })
              : undefined
          }
          version={ver.id}
          remaining={showReturned ? counts.return_requested : 0}
        />
      )}
      {planDestination?.section === 'notice' && ver.id !== batch.current_id && (
        <Notice
          message={tr(
            '通知对应历史版本。要继续办理，请切换到当前版本。',
            'This notice links to an earlier version. Switch to the current version to take action.',
          )}
        />
      )}
      {reviewStage && (
        <ReviewStatus focused={focus.active} selecting={selecting}>
          <HandoffProgress data={batch.owner === user.id ? undefined : ver.handoff} progress={progress} showLast={false} />
          {batch.owner === user.id && batch.review_nudge && canPlan(user.roles) && (
            <ReviewNudge key={ver.id} version={ver.id} revision={ver.revision} title={batch.title} reviewer={ver.reviewer_name}
              status={batch.review_nudge} disabled={staleRows || busy} notify={notify} />
          )}
        </ReviewStatus>
      )}
      {ver.seq > 1 && (
        <ReturnChanges
          key={'ReturnChanges:' + ver.id}
          id={ver.id}
          revision={ver.revision}
          focus={(id) =>
            proceed(() => {
              setBusy(true)
              openIssue(id, [id])
                .catch((e) => setError(e.message))
                .finally(() => setBusy(false))
            })
          }
        />
      )}
      {showReturned && !batch.released_count && (
        <Notice
          message={tr(
            `${counts.return_requested} 行需修改，已在明细中优先显示。`,
            `${counts.return_requested} rows need changes and appear first in the table.`,
          )}
        />
      )}
      {returnedDraft && feedbackCount > 0 && (
        <div className="feedback-summary">
          <span>
            {tr(
              `${feedbackCount} 行有历史退回意见，请按标注的版本和复审人核对。`,
              `${feedbackCount} rows have prior feedback. Check the version and reviewer shown.`,
            )}
          </span>
          <button type="button" className="text-button" disabled={busy}
            onClick={() => chooseFilter(filter === 'feedback' ? 'all' : 'feedback')}>
            {filter === 'feedback' ? tr('查看全部', 'Show all') : tr('查看有意见的行', 'Show these rows')}
          </button>
        </div>
      )}
      {editable &&
        batch.state === 'RETURNED' &&
        batch.events?.find((e: any) => e.action === '退回修改')?.detail.reason && (
          <Notice raw message={tr('本次整单说明 · ', 'Return message · ') +
            batch.events.find((e: any) => e.action === '退回修改').detail.reason} />
        )}
      {error && <Notice message={error} tone="error" />}
      {readError && (
        <div className="plan-read-error" role="alert">
          <span>{systemMessage(readError)}</span>
          <button
            className="text-button"
            disabled={busy}
            onClick={() => proceed(() => void load(ver.id, true))}
          >
            {systemText('重新读取')}
          </button>
        </div>
      )}
      {issueRows.length > 0 && (
        <div className="issue-list">
          {(issueListOpen ? issueRows : issueRows.slice(0, 6)).map((e, i) => (
            <button
              key={i}
              disabled={busy}
              onClick={() =>
                proceed(() => {
                  if (e.id) {
                    setBusy(true)
                    openIssue(e.id, issueRows.map((row) => row.id).filter(Boolean))
                      .catch((err) => setError(err.message))
                      .finally(() => setBusy(false))
                  } else {
                    setQ(e.material_code || '')
                    setFilter('all')
                    setSelected(new Set())
                    changeTable(EMPTY_TABLE)
                  }
                })
              }
            >
              <span>{e.material_code}</span>
              {planMessage(e.message)}
            </button>
          ))}
          {issueRows.length > 6 && (
            <button className="text-button" onClick={() => setIssueListOpen(!issueListOpen)}>
              {issueListOpen
                ? systemText('收起')
                : tr(`查看全部 ${issueRows.length} 项`, `View all ${issueRows.length} issues`)}
            </button>
          )}
        </div>
      )}
      {ver.id !== batch.current_id && (
        <div className="historical-context">
          <span>
            {systemText('正在查看历史版本 ·')} {tr(`第 ${ver.seq} 版`, `Version ${ver.seq}`)}
          </span>
          <button className="text-button" onClick={() => selectVersion()}>
            {systemText('返回最新版')}
          </button>
        </div>
      )}
      {history && (
        <VersionHistory
          batchId={batchId}
          key={'VersionHistory:' + ver.id}
          versions={batch.versions}
          selected={ver}
          revision={ver.revision}
          current={batch.current_id}
          busy={busy}
          onSelect={(id) => {
            setHistory(false)
            selectVersion(id)
          }}
          onClose={() => setHistory(false)}
        />
      )}
      {ledgerOpen && (
        <ReviewLedger
          version={ver.id}
          seq={ver.seq}
          versions={batch.versions}
          latest={ver.last_handoff}
          onClose={() => setLedgerOpen(false)}
        />
      )}
      {editable && (
        <RecoverDraft
          key={user.id + ver.id}
          owner={user.id}
          batchId={batchId}
          version={ver.id}
          revision={ver.revision}
          edits={edits}
          restore={draft.restore}
          disabled={busy || staleRows || !!detail || !!dialog || quickPending}
        />
      )}
      {reviewStage && !focus.active && basis}

      <section className={`panel plan-table-panel density-${density}`}>
        {!reviewStage && ((editable && counts.total > 0) || focus.active) && (
          <div className="plan-draft-line">
            {editable && counts.total > 0 && (
              <DraftIssues
                key={'DraftIssues:' + ver.id}
                versionId={ver.id}
                revision={ver.revision}
                edits={edits}
                busy={busy}
                onBasis={() => proceed(() => setDialog('basis'))}
                onRow={(id, ids) =>
                  proceed(() => {
                    setBusy(true)
                    openIssue(id, ids)
                      .catch((e) => setError(e.message))
                      .finally(() => setBusy(false))
                  })
                }
              />
            )}
            {focus.active && planCommands}
          </div>
        )}
        {reviewStage ? (
          <>
            <div className="plan-table-header" role="group" tabIndex={-1} aria-label={batch.title}>
              {!focus.active && (
                <div className="plan-head-summary">
                  <h2 tabIndex={-1}>{reviewing ? systemText('核对与复审') : systemText('计划明细')}</h2>
                  <span>{tr(`${counts.total} 行物料`, `${counts.total} line items`)}</span>
                </div>
              )}
              <div className="actions plan-head-workflow">
                {reviewing && (
                  <button
                    className="secondary compact"
                    aria-pressed={bulkMode || selected.size > 0}
                    disabled={busy || staleRows || !ver.total}
                    onClick={() => (selected.size ? readSelection('selection') : setBulkMode(!bulkMode))}
                  >
                    <CheckCheck size={16} />
                    {systemText('批量复审')}
                  </button>
                )}
                <button className="text-button" disabled={busy} onClick={() => setLedgerOpen(true)}>
                  <History size={15} />
                  {tr('操作记录', 'Activity history')}
                </button>
                <button className="text-button" disabled={busy} onClick={()=>proceed(()=>setDialog('files'))}>
                  {tr('文件任务','File tasks')}
                </button>
                {focus.active && workflowButtons}
              </div>
              <div className="actions plan-head-tools">
                {focus.active && (
                  <button
                    type="button"
                    className="icon-button plan-tool-icon"
                    disabled={busy}
                    onClick={() => setHistory(true)}
                    title={systemText('版本记录')}
                    aria-label={systemText('版本记录')}
                  >
                    <FileClock size={16} />
                  </button>
                )}
                {tableTools}
              </div>
            </div>
            {!focus.active && summary}
            <ReviewTabs
              groups={ver.review_groups}
              selected={filter}
              busy={busy}
              onSelect={chooseFilter}
              tabs={tabs}
            />
            <div className="list-toolbar">
              {search}
              <select
                aria-label={systemText('更多物料筛选')}
                disabled={busy}
                value={['ERROR', 'air', 'modified', 'abc:A', 'abc:B', 'abc:C'].includes(filter) ? filter : ''}
                onChange={(e) => chooseFilter(e.target.value || 'all')}
              >
                <option value="">{systemText('更多筛选')}</option>
                <option value="ERROR">{systemText('数据错误')}</option>
                <option value="air">{systemText('包含空运')}</option>
                <option value="modified">{systemText('已修改')}</option>
                <option value="abc:A">{systemText('物料分类 A')}</option>
                <option value="abc:B">{systemText('物料分类 B')}</option>
                <option value="abc:C">{systemText('物料分类 C')}</option>
              </select>
              <PurposePicker toolbar selected={filter} disabled={busy} change={chooseFilter} />
              <span className="spacer" />
              {viewControls}
              <button
                className="text-button"
                disabled={busy || !!exporting}
                aria-busy={exporting === 'filtered' || undefined}
                data-usage-target="export"
                aria-label={exporting === 'filtered' ? tr('正在导出…', 'Exporting…') : systemText('导出筛选')}
                onClick={() => proceed(() => doExport('filtered'))}
              >
                <ReviewPendingLabel busy={exporting === 'filtered'} waiting={tr('正在导出…', 'Exporting…')}>
                  <Download size={14} />
                  <span className="export-scope">{systemText('导出筛选')}</span>
                  <span className="export-short">{systemText('导出')}</span>
                </ReviewPendingLabel>
              </button>
            </div>
            {selectionBar}
          </>
        ) : (
          <div className="plan-table-header" role="group" tabIndex={-1} aria-label={batch.title}>
            {selectionBar || (
              <PlanFilters
                key={user.id}
                owner={user.id}
                reviewing={false}
                selected={filter}
                busy={busy}
                onSelect={chooseFilter}
                tabs={tabs}
              />
            )}
            {search}
            <div className="actions plan-head-tools">
              {viewControls}
              {tableTools}
            </div>
          </div>
        )}
        {!viewKeys.length ? (
          <div className="plan-scroll filtered-empty columns-empty">
            <span>{tr('当前视图没有可显示的数据列', 'No data columns are visible in this view')}</span>
            <button type="button" className="text-button" onClick={() => setColumnSettings(true)}>
              {tr('选择显示列', 'Choose columns')}
            </button>
            <button type="button" className="text-button" onClick={() => setView({ ...view, preset: 'quick' })}>
              {reviewStage ? tr('切换到快速审核', 'Switch to quick review') : tr('切换到简洁视图', 'Switch to essentials')}
            </button>
          </div>
        ) : <ReviewTable
          rangeKey={versionId + queryIdentity}
          loadRows={loadRows}
          openingDetail={workingOn === 'detail'}
          resetDimensionsRef={resetDimensionsRef}
          loadState={staleRows ? (readError ? 'failed' : 'pending') : 'ready'}
          filterContext={filterContext}
          onReorder={(keys) => customColumns(keys, hiddenTools, true)}
          layoutOwner={user.id}
          appearance={appearance}
          onAppearance={saveAppearance}
          onColumnSettings={() => setColumnSettings(true)}
          layoutPreset={view.preset}
          ver={{ ...ver, columns: scopedColumns }}
          visible={viewKeys}
          showSelection={(editable || reviewing) && (!hiddenTools.includes(CHECK_COLUMN) || (reviewing && bulkMode))}
          showActions={!hiddenTools.includes(ACTION_COLUMN)}
          state={tableState}
          onState={(next) => proceed(() => changeTable(next))}
          editable={editable}
          reviewing={reviewing}
          dirty={false}
          busy={busy}
          selected={selected}
          setSelected={setSelected}
          edits={edits}
          setNumber={setNumber}
          onDetail={(row, trigger) => proceed(() => openDetail(row, trigger))}
          quickActions={quickActions}
        />}
        {editable && !counts.total && (
          <div className="empty-plan-import">
            <button className="primary" data-usage-target="import" onClick={() => setDialog('import')}>
              <Upload size={16} />
              {systemText('导入计划')}
            </button>
          </div>
        )}
        <div className="table-footer">
          <label className="page-capacity">
            <span>{systemText('每页')}</span>
            <select
              aria-label={systemText('每页显示行数')}
              disabled={busy}
              value={capacity}
              onChange={(e) => {
                const value = e.target.value
                proceed(() => changeCapacity(value))
              }}
            >
              {pageCapacities.map((n) => (
                <option key={n} value={n}>
                  {n === 'all' ? systemText('全部') : n + systemText(' 行')}
                </option>
              ))}
            </select>
            <ChevronDown aria-hidden="true" size={14} />
          </label>
          <span className="plan-page-range">
            <span>{systemText('显示')} </span>
            {ver.total ? (page - 1) * ver.page_size + 1 : 0}–{Math.min(page * ver.page_size, ver.total)} /{' '}
            {ver.total}
            <span> {systemText('行')}</span>
          </span>
          <span
            role="status"
            aria-atomic="true"
            className={showReceipt ? 'quick-table-feedback' : 'review-sr-only'}
            data-error={recent?.stage === 'error' || undefined}
            title={recent?.message}
          >
            {recent && (
              <>
                {recent.code} · {recent.message}
              </>
            )}
          </span>
          <span className="spacer" />
          <PageNavigator
            page={page}
            pages={Math.max(1, Math.ceil(ver.total / ver.page_size))}
            disabled={busy || staleRows}
            onPage={(next) => proceed(() => setPage(next))}
          />
        </div>
      </section>
      <div className="plan-bottom-note">
        <span className="spacer" />
        {canPlan(user.roles) && (
          <button className="text-button" disabled={busy} onClick={() => proceed(() => setDialog('copy'))}>
            <Copy size={14} />
            {systemText('复制为新计划')}
          </button>
        )}
        {editable && (
          <button className="text-button" disabled={busy} onClick={() => proceed(() => setDialog('void'))}>
            {systemText('作废计划')}
          </button>
        )}
      </div>
      {dirty && (
        <div className="save-bar" data-usage-target="save">
          <span>
            <span className="unsaved-dot" />
            {Object.keys(edits).length} {systemText('行修改尚未保存')}
          </span>
          <span className="spacer" />
          <span className="save-keys">
            <kbd>Enter</kbd>
            {tr('下一行', 'Next row')}　
            <kbd>{/Mac|iPhone|iPad/.test(navigator.platform) ? '⌘ S' : 'Ctrl S'}</kbd>
            {tr('保存', 'Save')}
          </span>
          <button className="secondary" disabled={busy} onClick={draft.undoAll}>
            {systemText('撤销本次修改')}
          </button>
          <button
            className="primary"
            aria-keyshortcuts="Control+s Meta+s"
            title={tr('保存修改 (Ctrl / ⌘ + S)', 'Save changes (Ctrl / ⌘ + S)')}
            disabled={busy}
            aria-busy={workingOn === 'save' || undefined}
            onClick={() => save().catch(() => {})}
          >
            <ReviewPendingLabel busy={workingOn === 'save'} waiting={systemText('正在保存…')}>
              <Save size={16} />
              {systemText('保存修改')}
            </ReviewPendingLabel>
          </button>
        </div>
      )}
      {pending && (
        <Modal
          title={tr(
            `保存这 ${Object.keys(edits).length} 行修改？`,
            `Save changes to ${Object.keys(edits).length} rows?`,
          )}
          closeDisabled={busy}
          onClose={() => {
            if (!busy) setPending(null)
          }}
        >
          <div className="modal-body">
            {(error || readError) && <Notice message={error || readError} tone="error" />}
            <div className="modal-actions">
              <button className="text-button" disabled={busy} onClick={() => setPending(null)}>
                {systemText('继续编辑')}
              </button>
              <button className="secondary" disabled={busy} onClick={() => resume(false)}>
                {systemText('放弃并继续')}
              </button>
              <button className="primary" disabled={busy} onClick={() => resume(true)}>
                {busy ? systemText('正在保存…') : systemText('保存并继续')}
              </button>
            </div>
          </div>
        </Modal>
      )}
      {detail && (
        <ItemDrawer
          key={detail.id}
          row={detail}
          warehouse={batch.warehouse}
          ver={ver}
          tab={detailTab}
          setTab={setDetailTab}
          editable={editable}
          reviewing={reviewing}
          position={position}
          total={queue.length}
          onMove={advance}
          onDirty={setDrawerDirty}
          onClose={closeDetail}
          onSave={(v, next) => finishItem(v, next, false)}
          onReview={(v, next) => finishItem(v, next, true)}
        />
      )}
      {dialog === 'country' && <ChangeCountry plan={batch} notify={notify} close={() => setDialog('')}
        saved={(canOpen) => {
          if (canOpen) { void load(ver.id, true); onUpdate() } else onBack()
        }}
        refresh={() => { void load(ver.id, true); onUpdate() }} />}
      {dialog === 'rename' && <RenamePlan plan={batch} notify={notify} close={() => setDialog('')}
        saved={(title) => { setPlanTitle(title); onUpdate() }}
        refresh={() => { void load(ver.id, true); onUpdate() }} />}
      {['return', 'review', 'resetReview', 'reason', 'delete', 'void'].includes(dialog) && (
        <ActionDialog
          ver={ver}
          splitCount={splitReady ? approvedCount : 0}
          kind={dialog}
          reviewMeta={reviewMeta}
          count={dialog === 'return' ? rejectedCount : selected.size}
          onClose={() => setDialog('')}
          onConfirm={confirmAction}
        />
      )}
      {rejectPopover}
      {dialog === 'transfer' && reviewing && (
        <ReviewTransfer
          versionId={ver.id}
          handoff={ver.handoff}
          progress={progress}
          onClose={() => setDialog('')}
          onTransfer={transferReview}
        />
      )}
      {['submit', 'finalize', 'rejectPlan'].includes(dialog) && (
        <ConfirmationDialog
          kind={dialog}
          ver={ver}
          onChanged={() => {
            setDialog('')
            load(ver.id)
          }}
          onItem={openIssue}
          onClose={() => setDialog('')}
          onConfirm={confirmAction}
        />
      )}
      {dialog === 'add' && (
        <AddMaterial
          ver={ver}
          onClose={() => setDialog('')}
          onAdd={async (item) => {
            await execute(
              () => api(`/versions/${ver.id}/items`, { revision: ver.revision, items: [item] }),
              systemText('物料已添加'),
            )
            setDialog('')
          }}
        />
      )}
      {dialog === 'files' && <FileJobs version={ver.id} editable={editable}
        close={()=>setDialog('')} resume={id=>{setResumeJob(id);setDialog('import')}}/>}
      {dialog === 'import' && (
        <ImportPlan
          resumeJob={resumeJob}
          warehouse={batch.warehouse}
          legacyPeriod={batch.period_info?.kind === 'legacy'}
          ver={ver}
          onClose={() => {setResumeJob(undefined);setDialog('')}}
          onDone={async (skipped, adopted) => {
            setResumeJob(undefined)
            setDialog('')
            await load()
            onUpdate()
            notify(
              [
                adopted
                  ? tr(
                      `计划已导入，已采用 ${adopted} 行调整量`,
                      `Plan imported with ${adopted} revised sea quantities.`,
                    )
                  : systemText('计划已导入，请开始自审'),
                skipped ? tr(`已跳过 ${skipped} 行已放行物料`, `Skipped ${skipped} released lines.`) : '',
              ]
                .filter(Boolean)
                .join(' · '),
            )
          }}
        />
      )}
      {dialog === 'copy' && (
        <CopyPlan
          plannerName={user.name}
          batch={batch}
          version={ver}
          onClose={() => setDialog('')}
          onCreated={(id) => {
            setDialog('')
            onUpdate()
            onOpenBatch(id)
            notify(systemText('已创建计划副本'))
          }}
        />
      )}
      {dialog === 'basis' && (
        <BasisDialog
          warehouse={batch.warehouse}
          ver={ver}
          onClose={() => setDialog('')}
          onDone={async () => {
            setDialog('')
            await load()
            onUpdate()
            notify(systemText('计算依据已更新'))
          }}
        />
      )}
    </div>
  )
}

function DatabaseIcon() {
  return <FileSpreadsheet size={14} />
}
