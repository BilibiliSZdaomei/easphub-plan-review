import {
  Bell,
  ChartColumn,
  ChevronDown,
  ClipboardCheck,
  Database,
  HardDrive,
  History,
  Layers3,
  LayoutDashboard,
  Menu,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  SlidersHorizontal,
  Users,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { version as appVersion } from '../package.json'
import ActionFeedback, { type FeedbackMessage, type Notify } from './ActionFeedback'
import { api, setCsrf } from './api'
import { clearTemplateCache } from './templateDownload'
import { loadPage } from './workspace/loadPage'
import BrandLoading, { useDelayedLoading } from './BrandLoading'
import { systemText, tr, useLanguage } from './i18n'
import DisplayControls from './workspace/DisplayControls'
import { useWorkspaceMotion } from './motion'
import NotificationCenter, { defaultInbox, NotificationPreview, type InboxItem } from './NotificationCenter'
import { ToolMenu } from './plan/ToolMenu'
import PersonalAccount from './PersonalAccount'
import RefreshButton from './RefreshButton'
import type { ReviewExit } from './plan/useReviewVisit'
import type { PlanDestination } from './plan/workflow'
import { clearPlanPosition, pinnedRound, readPlanReload, rememberPlanRoute, type PlanPosition } from './plan/planReload'
import { easphubPlatformUrl } from './platformLink'
import { remember } from './preferences'
import { canAdmin, canPlan, canReview as hasReviewRole } from './roles'
import { SidebarResize, useSidebarSize } from './SidebarResize'
import './sign-in.css'
import { Notice } from './ui'
import { useUsageTracking } from './useUsageTracking'
import { WarehouseCatalog } from './WarehouseLabel'
import NewPlan from './workspace/NewPlan'
import Password from './workspace/Password'
import PlanQueue from './workspace/PlanQueue'
import { Login } from './workspace/SignIn'
import { useQueueFilters } from './workspace/useQueueFilters'
import { useWorkspaceData } from './workspace/useWorkspaceData'

const PlanView = loadPage(() => import('./PlanView'))
const preparePlanView = PlanView.preload
if (/^[0-9a-f]{32}$/.test(new URLSearchParams(location.search).get('plan') ?? '')) preparePlanView()
const DataCenter = loadPage(() => import('./DataCenter'))
const RuleCenter = loadPage(() => import('./RuleCenter'))
const CatalogCenter = loadPage(() => import('./CatalogCenter'))
const Accounts = loadPage(() => import('./Accounts'))
const StorageCenter = loadPage(() => import('./StorageCenter'))
const UsageInsights = loadPage(() => import('./UsageInsights'))
const queueViews = ['home', 'plans', 'history']

function ManagementMenu({ owner, children }: { owner: string; children: ReactNode }) {
  const preference = 'plan-review.management.open:' + owner
  const [open, setOpen] = useState(() => {
    try {
      return localStorage.getItem(preference) !== 'false'
    } catch {
      return true
    }
  })
  function rememberOpen(next: boolean) {
    setOpen(next)
    try {
      localStorage.setItem(preference, String(next))
    } catch {
      /* Keep the choice for this session. */
    }
  }
  return (
    <details
      className="management"
      open={open}
      onToggle={(e) => {
        if (e.currentTarget.open !== open) rememberOpen(e.currentTarget.open)
      }}
    >
      <summary
        onClick={(e) => {
          e.preventDefault()
          rememberOpen(!open)
        }}
      >
        <SlidersHorizontal size={17} aria-hidden="true" />
        {systemText('管理')}
        <ChevronDown size={12} aria-hidden="true" />
      </summary>
      {children}
    </details>
  )
}

export default function App() {
  useLanguage()
  const [user, setUser] = useState<any>(null),
    [checking, setChecking] = useState(true)
  const [signingIn, setSigningIn] = useState(false),
    [openingWorkspace, setOpeningWorkspace] = useState(true)
  const showBrand = useDelayedLoading(checking || Boolean(user && openingWorkspace))
  const [passwordChangedFor, setPasswordChangedFor] = useState('')

  const [view, setView] = useState('home'),
    [unsaved, setUnsaved] = useState(false),
    [batchId, setBatchId] = useState<string | null>(null)
  // Unsubmitted notes follow in-app navigation, but never survive a sign-out or reload.
  const reviewNotes = useMemo(() => new Map<string, string>(), [user?.id])
  const queue = useQueueFilters()
  const { scopeWarehouse } = queue.filters
  const [error, setError] = useState(''),
    [toast, setToast] = useState<FeedbackMessage | null>(null),
    [newOpen, setNewOpen] = useState(false),
    [passwordOpen, setPasswordOpen] = useState<false | 'manual' | 'account-password'>(false)
  const [eaTheme, setEaTheme] = useState<'light' | 'dark'>(() =>
    document.documentElement.dataset.eaMode === 'dark' ? 'dark' : 'light',
  )
  const [eaNavOpen, setEaNavOpen] = useState(false)
  const sidebar = useSidebarSize()
  const [inboxFilters, setInboxFilters] = useState(defaultInbox)
  const [profileOpen, setProfileOpen] = useState(false)
  const reviewExit = useRef<ReviewExit | null>(null)
  const signingOut = useRef(false)
  const flushUsage = useUsageTracking(
    checking || openingWorkspace ? undefined : user?.id,
    profileOpen ? 'profile' : view,
    batchId,
  )
  const [planOrigin, setPlanOrigin] = useState('plans')
  const [planDestination, setPlanDestination] = useState<PlanDestination | null>(null)
  const [planPosition, setPlanPosition] = useState<PlanPosition | null>(null)
  const listPosition = useRef({ scroll: 0, focusId: '' })
  const restorePosition = useRef(false)
  const main = useRef<HTMLElement>(null)
  const destination = user && !checking && !openingWorkspace ? view + ':' + (batchId ?? '') : null
  useWorkspaceMotion(main, destination)
  useEffect(() => {
    if (!restorePosition.current || view === 'plan') return
    restorePosition.current = false
    const previous = listPosition.current
    const frame = requestAnimationFrame(() => {
      window.scrollTo(0, previous.scroll)
      document.getElementById(previous.focusId)?.focus({ preventScroll: true })
    })
    return () => cancelAnimationFrame(frame)
  }, [view])
  useEffect(() => {
    if (!eaNavOpen) return
    const dismiss = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setEaNavOpen(false)
        document.getElementById('ea-nav-toggle')?.focus()
      }
    }
    window.addEventListener('keydown', dismiss)
    return () => window.removeEventListener('keydown', dismiss)
  }, [eaNavOpen])
  useEffect(() => {
    document.documentElement.dataset.eaMode = eaTheme
    remember('easphub.app.theme', eaTheme)
  }, [eaTheme])
  const notify = useCallback<Notify>(
    (text, tone = 'success', celebration) =>
      setToast((previous) => ({ id: (previous?.id ?? 0) + 1, text, tone, celebration })),
    [],
  )
  const dismissToast = useCallback(() => setToast(null), [])

  useEffect(() => {
    setToast(null)
    window.addEventListener('pagehide', clearTemplateCache)
    return () => {
      clearTemplateCache()
      window.removeEventListener('pagehide', clearTemplateCache)
    }
  }, [user?.id])
  const fail = useCallback((e: any, showError: (message: string) => void = setError) => {
    showError(e.message || String(e))
    if (e.status === 401) {
      setSigningIn(false)
      setUser(null)
      setBatchId(null)
    }
  }, [])

  const ready = useCallback(() => {
    setOpeningWorkspace(false)
    setSigningIn(false)
  }, [])
  const queueVisible = queueViews.includes(view)
  const {
    batches,
    pageData,
    warehouses,
    inboxPreview,
    refresh,
    planReadError,
    inboxReadError,
    setPlanReadError,
    setInboxReadError,
    load,
    refreshInbox,
    cancel,
  } = useWorkspaceData(user?.id, fail, ready, queueVisible, view, queue.filters)
  const showRefreshProgress = useDelayedLoading(refresh)
  useEffect(() => {
    api('/session-state')
      .then((r) => {
        setUser(r.user)
        setCsrf(r.csrf)
      })
      .catch(() => {})
      .finally(() => setChecking(false))
  }, [])
  useEffect(() => {
    if (!unsaved) return
    const block = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', block)
    return () => window.removeEventListener('beforeunload', block)
  }, [unsaved])
  useEffect(() => {
    if (!user?.id || checking) return
    const url = new URL(window.location.href),
      id = url.searchParams.get('plan')
    const restored = readPlanReload(user.id, url)
    if (restored) {
      const { batchId, origin, position } = restored
      const pinned = pinnedRound(position)
      openBatch(batchId, true, pinned ? { section: 'round', round: pinned } : null, position)
      setPlanOrigin(origin)
      return
    }
    if (!id && url.searchParams.has('work')) {
      nav(canAdmin(user.roles) ? 'teamUsage' : 'myUsage')
      return
    }
    if (!id || !/^[0-9a-f]{32}$/.test(id)) return
    const section = url.searchParams.get('section'),
      round = url.searchParams.get('round')
    const destination =
      (section === 'released' || section === 'returned') && round && /^[0-9a-f]{32}$/.test(round)
        ? ({ section, round } as PlanDestination)
        : null
    for (const key of ['plan', 'section', 'round']) url.searchParams.delete(key)
    window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash)
    openBatch(id, true, destination)
  }, [user?.id, checking])
  useEffect(() => {
    if (checking) return
    const route = user?.id && view === 'plan' && batchId ? { owner: user.id, batchId, origin: planOrigin } : null
    rememberPlanRoute(route)
    if (route) return clearPlanPosition
  }, [checking, user?.id, view, batchId, planOrigin])
  const admin = canAdmin(user?.roles ?? [])
  const [storageLevel, setStorageLevel] = useState('ok')
  useEffect(() => {
    if (!admin) return
    let active = true
    const check = () => api('/admin/storage/capacity')
      .then(disk => { if (active) setStorageLevel(disk.level) })
      .catch(() => {})
    void check()
    const timer = window.setInterval(check, 300000)
    return () => { active = false; window.clearInterval(timer) }
  }, [admin, user?.id])
  const reviewer = hasReviewRole(user?.roles ?? [])
  const planner = canPlan(user?.roles ?? [])
  function leave() {
    return !unsaved || window.confirm(systemText('有未保存的修改，放弃并离开？'))
  }
  function nav(name: string, filter = 'all', keepScope = false, confirmed = false) {
    if (name !== view && !confirmed && !leave()) return
    setEaNavOpen(false)
    document.getElementById('ea-account-menu')?.removeAttribute('open')
    if (name !== view) {
      setUnsaved(false)
      restorePosition.current = false
      window.scrollTo({ top: 0, behavior: 'instant' })
    }

    queue.navigate(filter, keepScope, name === view)
    setView(name)
    setBatchId(null)
    setError('')
    if (queueViews.includes(name)) void load()
  }
  function openBatch(
    id: string,
    confirmed = false,
    destination: PlanDestination | null = null,
    position: PlanPosition | null = null,
  ) {
    if (view === 'plan' && batchId === id) return true
    if (!confirmed && !leave()) return false
    if (view !== 'plan') {
      setPlanOrigin(view)
      listPosition.current = { scroll: window.scrollY, focusId: document.activeElement?.id || '' }
    }
    setEaNavOpen(false)
    setUnsaved(false)
    setPlanDestination(destination)
    setPlanPosition(position)
    setBatchId(id)
    setView('plan')
    setError('')
    window.scrollTo(0, 0)
    return true
  }
  function backToList() {
    restorePosition.current = true
    setUnsaved(false)
    setBatchId(null)
    setError('')
    setView(planOrigin)
    load()
  }
  async function openNote(note: InboxItem) {
    if (!leave()) return
    try {
      await api('/notifications/' + note.id + '/seen', {})
      openBatch(
        note.batch_id,
        true,
        note.version_id
          ? {
              section: note.action === 'EDIT' && note.kind === 'RETURNED' ? 'returned' : 'notice',
              round: note.version_id,
            }
          : null,
      )
      refreshInbox()
    } catch (e) {
      fail(e)
      refreshInbox()
    }
  }

  async function logout() {
    if (signingOut.current || !leave()) return
    signingOut.current = true
    const visit = reviewExit.current
    try {
      // Give the final counts a chance to reach the server while authenticated.
      // A slow or unavailable reporting endpoint must never hold up sign-out.
      await Promise.race([
        Promise.allSettled([flushUsage(), visit?.prepare()]),
        new Promise<void>((resolve) => window.setTimeout(resolve, 300)),
      ])
      await api('/sessions/current', undefined, 'DELETE')
      cancel()
      setUser(null)
      setUnsaved(false)
      setBatchId(null)
      setView('home')
    } catch (e) {
      if (reviewExit.current === visit) visit?.resume()
      fail(e)
    } finally {
      signingOut.current = false
    }
  }
  if (checking || !user || (openingWorkspace && view !== 'plan'))
    return (
      <>
        {!checking && (!user || signingIn) && (
          <div hidden={showBrand}>
            <Login
              busy={signingIn}
              onBusy={setSigningIn}
              passwordChangedFor={passwordChangedFor}
              eaTheme={eaTheme}
              onThemeChange={setEaTheme}
              onLogin={(u, accountPassword) => {
                setOpeningWorkspace(true)
                setPasswordChangedFor('')
                cancel()
                setInboxFilters(defaultInbox)
                setView('home')
                setBatchId(null)
                queue.clearFilters()
                setUnsaved(false)
                setNewOpen(false)
                setPasswordOpen(accountPassword ? 'account-password' : false)
                setPlanOrigin('plans')
                setEaNavOpen(false)
                setUser(u)
                setError('')
              }}
            />
          </div>
        )}
        {showBrand && <BrandLoading theme={eaTheme} />}
      </>
    )
  const plansLabel = systemText(reviewer ? '计划复审' : '计划列表')
  const platformUrl = easphubPlatformUrl(eaTheme)
  const unreadCount = inboxPreview?.counts.unread ?? 0
  const bellLabel = tr('通知中心，未读 ' + unreadCount + ' 条', 'Notifications, ' + unreadCount + ' unread')
  const bell = (
    <>
      <Bell size={18} />
      {unreadCount > 0 && <b key={unreadCount}>{unreadCount > 99 ? '99+' : unreadCount}</b>}
    </>
  )
  const section = view === 'plan' ? planOrigin : view
  const sectionName =
    section === 'storage' ? tr('存储管理', 'Storage') : section === 'materials'
      ? systemText('物料主数据')
      : section === 'catalogs'
        ? tr('分类清单', 'Classification lists')
        : section === 'myUsage'
          ? tr('我的工作记录', 'My work records')
          : section === 'teamUsage'
            ? tr('团队工作记录', 'Team work records')
            : systemText(
                section === 'history'
                  ? '历史记录'
                  : section === 'plans'
                    ? plansLabel
                    : section === 'data'
                      ? '数据中心'
                      : section === 'rules'
                        ? '审核标准'
                        : section === 'accounts'
                          ? '人员与权限'
                          : section === 'inbox'
                            ? '通知中心'
                            : '工作台',
              )

  function renderPage() {
    if (view === 'plan' && batchId)
      return (
        <PlanView
          key={batchId}
          displayControls={<DisplayControls focus theme={eaTheme} onThemeChange={setEaTheme} />}
          reviewNotes={reviewNotes}
          reviewExit={reviewExit}
          batchId={batchId}
          showApproval={!passwordOpen && !profileOpen && ['plans', 'home', 'inbox'].includes(planOrigin)}
          initialVersion={batches.find((b) => b.id === batchId)?.current_id}
          planDestination={planDestination}
          restored={planPosition}
          user={user}
          backLabel={tr('返回' + sectionName, 'Back to ' + sectionName)}
          onBack={backToList}
          onUpdate={load}
          notify={notify}
          onDirty={setUnsaved}
          onOpenBatch={(id) => openBatch(id, true)}
        />
      )
    if (view === 'inbox')
      return (
        <NotificationCenter
          admin={admin}
          filters={inboxFilters}
          onFilter={setInboxFilters}
          warehouses={warehouses}
          onOpen={openNote}
          onChanged={refreshInbox}
        />
      )
    if (view === 'data') return <DataCenter warehouses={warehouses} notify={notify} user={user} />
    if (reviewer && view === 'catalogs') return <CatalogCenter onDirty={setUnsaved} notify={notify} />
    if (reviewer && (view === 'rules' || view === 'materials'))
      return (
        <RuleCenter
          key={view}
          materials={view === 'materials'}
          warehouses={warehouses}
          warehouse={scopeWarehouse}
          notify={notify}
          user={user}
          onDirty={setUnsaved}
        />
      )
    if (view === 'myUsage' || (admin && view === 'teamUsage'))
      return (
        <UsageInsights
          key={view}
          scope={view === 'myUsage' ? 'me' : 'team'}
          user={user}
          warehouses={warehouses}
          onLocate={(id, round, code) =>
            openBatch(id, false, code ? { section: 'material', round, code } : { section: 'round', round })
          }
        />
      )
    if (admin && view === 'storage') return <StorageCenter />
    if (view === 'accounts') return <Accounts warehouses={warehouses} notify={notify} user={user} />

    return (
      <PlanQueue
        queue={queue}
        notify={notify}
        showApproval={!passwordOpen && !newOpen && !profileOpen && !planReadError}
        warehouses={warehouses}
        batches={batches}
        pageData={pageData}
        user={user}
        reviewer={reviewer}
        planner={planner}
        view={view}
        refresh={refresh}
        load={load}
        inboxPreview={inboxPreview}
        openBatch={openBatch}
        preparePlanView={preparePlanView}
        onNew={() => setNewOpen(true)}
        plansLabel={plansLabel}
      />
    )
  }
  return (
    <WarehouseCatalog.Provider value={warehouses}>
      <div
        ref={sidebar.shellRef}
        style={
          sidebar.width ? ({ '--plan-sidebar-user-width': sidebar.width + 'px' } as CSSProperties) : undefined
        }
        className={
          'app-shell' +
          (eaNavOpen ? ' ea-sidebar-open' : '') +
          (sidebar.collapsed ? ' sidebar-collapsed' : '')
        }
      >
        {showRefreshProgress && <div className="brand-wait-track shell-read-progress" aria-hidden="true" />}
        <button
          className="ea-nav-backdrop"
          hidden={!eaNavOpen}
          type="button"
          aria-label={systemText('关闭导航')}
          onClick={() => {
            setEaNavOpen(false)
            document.getElementById('ea-nav-toggle')?.focus()
          }}
        />
        <header className="main-nav" id="ea-app-navigation">
          <a
            className="brand"
            href="#"
            onClick={(e) => {
              e.preventDefault()
              nav('home')
            }}
          >
            <span className="ea-platform-logo" role="img" aria-label="EASPhub" />
          </a>
          <div className="ea-app-identity">
            <ClipboardCheck size={18} />
            <div>
              <strong>{systemText('计划审核')}</strong>
            </div>
          </div>
          <nav aria-label={systemText('主导航')}>
            <button
              className={section === 'home' ? 'active' : ''}
              aria-current={section === 'home' ? 'page' : undefined}
              onClick={() => nav('home')}
            >
              <LayoutDashboard size={17} />
              {systemText('工作台')}
            </button>
            <button
              className={section === 'plans' ? 'active' : ''}
              aria-current={section === 'plans' ? 'page' : undefined}
              onClick={() => nav('plans')}
            >
              <ClipboardCheck size={17} />
              {plansLabel}
            </button>
            <button
              className={section === 'history' ? 'active' : ''}
              aria-current={section === 'history' ? 'page' : undefined}
              onClick={() => nav('history')}
            >
              <History size={17} />
              {systemText('历史记录')}
            </button>
            {planner && (
              <button
                className={section === 'myUsage' ? 'active' : ''}
                aria-current={section === 'myUsage' ? 'page' : undefined}
                onClick={() => nav('myUsage')}
              >
                <ChartColumn size={17} />
                {tr('我的工作记录', 'My work records')}
              </button>
            )}
            {reviewer && (
              <ManagementMenu key={user.id} owner={user.id}>
                <div className="dropdown">
                  <button aria-current={section === 'data' ? 'page' : undefined} onClick={() => nav('data')}>
                    <Database size={15} />
                    {systemText('数据中心')}
                  </button>
                  <button
                    aria-current={section === 'rules' ? 'page' : undefined}
                    onClick={() => nav('rules', 'all', true)}
                  >
                    <SlidersHorizontal size={15} />
                    {systemText('审核标准')}
                  </button>
                  <button
                    aria-current={section === 'materials' ? 'page' : undefined}
                    onClick={() => nav('materials', 'all', true)}
                  >
                    <Package size={15} />
                    {systemText('物料主数据')}
                  </button>
                  <button
                    aria-current={section === 'catalogs' ? 'page' : undefined}
                    onClick={() => nav('catalogs')}
                  >
                    <Layers3 size={15} />
                    {tr('分类清单', 'Classification lists')}
                  </button>
                  {admin && (
                    <button
                      aria-current={section === 'accounts' ? 'page' : undefined}
                      onClick={() => nav('accounts')}
                    >
                      <Users size={15} />
                      {systemText('人员与权限')}
                    </button>
                  )}
                  {admin && (
                    <button
                      aria-current={section === 'teamUsage' ? 'page' : undefined}
                      onClick={() => nav('teamUsage')}
                    >
                      <ChartColumn size={15} />
                      {tr('团队工作记录', 'Team work records')}
                    </button>
                  )}
                  {admin && (
                    <button aria-current={section === 'storage' ? 'page' : undefined} onClick={() => nav('storage')}>
                      <HardDrive size={15} />
                      {tr('存储管理', 'Storage')}
                      {storageLevel !== 'ok' && (
                        <small style={{ color: storageLevel === 'warning' ? 'var(--ea-warning)' : 'var(--ea-danger)' }}>
                          {storageLevel === 'stop' ? tr('已限写', 'Limited') : storageLevel === 'critical' ? tr('紧张', 'Low') : tr('预警', 'Alert')}
                        </small>
                      )}
                    </button>
                  )}
                </div>
              </ManagementMenu>
            )}
          </nav>
          <div className="nav-right">
            {platformUrl && (
              <a className="platform-back" href={platformUrl}>
                {systemText('← EASPhub 工作台')}
              </a>
            )}
            <PersonalAccount
              key={user.id}
              user={user}
              onProfileChange={setProfileOpen}
              onUsage={planner ? () => nav('myUsage') : undefined}
              onPassword={() => setPasswordOpen('manual')}
              onLogout={logout}
              onUpdate={(updated) => {
                setUser((current: any) => (current?.id === updated.id ? updated : current))
                notify(tr('头像已更新', 'Avatar updated'))
              }}
            />
          </div>
        </header>
        {!sidebar.collapsed && <SidebarResize shellRef={sidebar.shellRef} onCommit={sidebar.saveWidth} />}
        <div className="ea-topbar">
          <button
            type="button"
            className="sidebar-collapse"
            aria-label={sidebar.collapsed ? systemText('展开侧栏') : systemText('收起侧栏')}
            title={sidebar.collapsed ? systemText('展开侧栏') : systemText('收起侧栏')}
            aria-controls="ea-app-navigation"
            aria-expanded={!sidebar.collapsed}
            onClick={sidebar.toggle}
          >
            {sidebar.collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </button>
          <button
            type="button"
            id="ea-nav-toggle"
            className="ea-nav-toggle"
            aria-label={systemText('打开应用导航')}
            aria-controls="ea-app-navigation"
            aria-expanded={eaNavOpen}
            onClick={() => setEaNavOpen(!eaNavOpen)}
          >
            <Menu size={20} />
          </button>
          <div className="ea-topbar__crumb">
            <span>{systemText('工作空间')}</span>
            <span aria-hidden="true">/</span>
            <span>{systemText('计划审核')}</span>
            <span aria-hidden="true">/</span>
            <strong>{sectionName}</strong>
          </div>
          <div className="ea-topbar__actions">
            {queueVisible && (
              <RefreshButton
                key={view}
                className="queue-refresh"
                size={17}
                label={systemText('刷新计划')}
                pending={refresh}
                onRefresh={() => load(true)}
              />
            )}
            {view === 'home' ? (
              <ToolMenu kind="notifications" label={bellLabel} trigger={bell}>
                {(close) => (
                  <NotificationPreview
                    data={inboxPreview}
                    onOpen={(note) => {
                      close()
                      void openNote(note)
                    }}
                    onAll={() => {
                      close()
                      nav('inbox')
                    }}
                  />
                )}
              </ToolMenu>
            ) : (
              <button
                type="button"
                className="inbox-bell"
                aria-current={section === 'inbox' ? 'page' : undefined}
                aria-label={bellLabel}
                title={systemText('通知中心')}
                onClick={() => nav('inbox')}
              >
                {bell}
              </button>
            )}
            <DisplayControls theme={eaTheme} onThemeChange={setEaTheme} />
          </div>
        </div>
        <main ref={main} className="main-content" data-view={view}>
          {(error || planReadError || inboxReadError) && (
            <div className="dismiss-notice">
              <Notice message={error || planReadError || inboxReadError} tone="error" />
              <button
                onClick={() => {
                  if (error) setError('')
                  else if (planReadError) setPlanReadError('')
                  else setInboxReadError('')
                }}
                aria-label={systemText('关闭提示')}
              >
                ×
              </button>
            </div>
          )}
          {renderPage()}
        </main>
        <footer>
          <span>
            <i className="live-dot" />
            {systemText('EASP Hub · 计划业务提效')}
          </span>
          <span>v{appVersion}</span>
        </footer>
        <ActionFeedback message={toast} onDismiss={dismissToast} />
        {newOpen && (
          <NewPlan
            plannerName={user.name}
            warehouses={warehouses}
            initialWarehouse={scopeWarehouse}
            onClose={() => setNewOpen(false)}
            onCreated={(b) => {
              setNewOpen(false)
              load()
              openBatch(b.id)
            }}
          />
        )}

        {passwordOpen && (
          <Password
            username={user.username}
            accountPassword={passwordOpen === 'account-password'}
            beforeSubmit={leave}
            onClose={() => setPasswordOpen(false)}
            onDone={() => {
              setPasswordOpen(false)
              cancel()
              setUnsaved(false)
              setPasswordChangedFor(user.username)
              setUser(null)
            }}
          />
        )}
      </div>
    </WarehouseCatalog.Provider>
  )
}
