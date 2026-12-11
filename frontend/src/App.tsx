import PersonalAccount from './PersonalAccount'
import {useUsageTracking} from './useUsageTracking'
import BrandLoading,{Busy,useDelayedLoading} from './BrandLoading'
import RefreshButton,{type RefreshResult} from './RefreshButton'
import LanguageSwitcher from './LanguageSwitcher'
import {tr,systemText,useLanguage,warehouseName} from './i18n'
import ActionFeedback,{type FeedbackMessage} from './ActionFeedback'
import {periodLabel,defaultPlanTitle} from './periods'
import WarehouseLabel,{WarehouseCatalog,WarehouseSelect} from './WarehouseLabel'
import { easphubPlatformUrl } from "./platformLink";
import wordmarkLight from './brand/mono-neutral-light.svg'
import wordmarkDark from './brand/mono-neutral-dark.svg'
import cubeLight from './brand/facet-blue-light.svg'
import cubeDark from './easphub-symbol.svg'
import './sign-in.css'
import {Fragment,lazy,Suspense,useState,useEffect,useLayoutEffect,FormEvent,useCallback,useRef,type CSSProperties,type ReactNode} from 'react'
import {SidebarResize,useSidebarSize} from './SidebarResize'
import {canPlan,canReview as hasReviewRole} from './roles'
import {ArrowRight,ArrowUpRight,Plus,Search,ClipboardCheck,CheckCircle2,SlidersHorizontal,Database,Users,ChevronDown,Bell,Layers3,Eye,EyeOff,LayoutDashboard,History,Menu,PanelLeftClose,PanelLeftOpen,Sun,Moon,ChartColumn,UserRound,LockKeyhole} from 'lucide-react'
import {api,setCsrf,planStateLabel,date,localDay,completedStates} from './api'
import {Badge,Empty,Modal,Notice,useFormExit} from './ui'
import type {PlanDestination} from './PlanView'
import PlanOverview from './PlanOverview'
import NotificationCenter,{NotificationPreview,defaultInbox,type InboxItem,type InboxPage} from './NotificationCenter'
import {currentWeek,weekLabel} from './periods'
import PasswordField from './PasswordField'
import SnapshotPicker from './SnapshotPicker'

const loadPlanView=()=>import('./PlanView')
const PlanView=lazy(loadPlanView)
function preparePlanView(){void loadPlanView().catch(()=>{})}
if (/^[0-9a-f]{32}$/.test(new URLSearchParams(location.search).get('plan')??'')) preparePlanView()
const DataCenter=lazy(()=>import('./DataCenter'))
const RuleCenter=lazy(()=>import('./RuleCenter'))
const CatalogCenter=lazy(()=>import('./CatalogCenter'))
const Accounts=lazy(()=>import('./Accounts'))
const UsageInsights=lazy(()=>import('./UsageInsights'))

function ManagementMenu({owner,children}:{owner:string;children:ReactNode}) {
 const preference='plan-review.management.open:'+owner
 const [open,setOpen]=useState(()=>{
  try { return localStorage.getItem(preference)!=='false' } catch { return true }
 })
 function rememberOpen(next:boolean){
  setOpen(next)
  try {localStorage.setItem(preference,String(next))} catch { /* Keep the choice for this session. */ }
 }
 return <details className="management" open={open} onToggle={e=>{
  if(e.currentTarget.open!==open)rememberOpen(e.currentTarget.open)
 }}>
  <summary onClick={e=>{e.preventDefault();rememberOpen(!open)}}><SlidersHorizontal size={17} aria-hidden="true"/>{systemText("管理")}<ChevronDown size={12} aria-hidden="true"/></summary>
  {children}
 </details>
}

export default function App(){
 useLanguage()
 const [user,setUser]=useState<any>(null),[checking,setChecking]=useState(true)
 const [signingIn,setSigningIn]=useState(false),[openingWorkspace,setOpeningWorkspace]=useState(true)
 const [loginIntro,setLoginIntro]=useState(false)
 const finishLoginIntro=useCallback(()=>setLoginIntro(false),[])
 const showLoading=useDelayedLoading(checking||Boolean(user&&openingWorkspace))
 const showBrand=loginIntro||showLoading
 const [passwordChangedFor,setPasswordChangedFor]=useState('')
 const [view,setView]=useState('home'),[unsaved,setUnsaved]=useState(false),[scopeWarehouse,setScopeWarehouse]=useState(''),[fromDay,setFromDay]=useState(''),[toDay,setToDay]=useState(''),[batchId,setBatchId]=useState<string|null>(null),[batches,setBatches]=useState<any[]>([]),[warehouses,setWarehouses]=useState<any[]>([])
 const [error,setError]=useState(''),[toast,setToast]=useState<FeedbackMessage|null>(null),[newOpen,setNewOpen]=useState(false),[passwordOpen,setPasswordOpen]=useState<false|'manual'|'account-password'>(false),[refresh,setRefresh]=useState(false),[search,setSearch]=useState(''),[state,setState]=useState('all')
 const [eaTheme,setEaTheme]=useState<'light'|'dark'>(()=>document.documentElement.dataset.eaMode==='dark'?'dark':'light')
 const showRefreshProgress=useDelayedLoading(refresh)
 const [planReadError,setPlanReadError]=useState(''),[inboxReadError,setInboxReadError]=useState('')
 const [eaNavOpen,setEaNavOpen]=useState(false)
 const sidebar=useSidebarSize()
 const [inboxPreview,setInboxPreview]=useState<InboxPage|null>(null),[inboxFilters,setInboxFilters]=useState(defaultInbox)
 const inboxEpoch=useRef(0),inboxReading=useRef(false)
 const [scopePeriod,setScopePeriod]=useState('')
 const [profileOpen,setProfileOpen]=useState(false)
 const flushUsage=useUsageTracking(checking||openingWorkspace?undefined:user?.id,profileOpen?'profile':view,batchId)
 const [planOrigin,setPlanOrigin]=useState('plans')
 const [planDestination,setPlanDestination]=useState<PlanDestination|null>(null)
 const [chosenPreview,setChosenPreview]=useState<string|null>()
 const listPosition=useRef({scroll:0,focusId:''})
 const restorePosition=useRef(false)
 const main=useRef<HTMLElement>(null)
 const destination=user&&!checking&&!openingWorkspace?view+':'+(batchId??''):null
 const lastDestination=useRef<string|null>(null)
 useLayoutEffect(()=>{
  const previous=lastDestination.current
  lastDestination.current=destination
  const element=main.current
  if(!element||!previous||!destination||previous===destination||!element.animate||
      window.matchMedia('(prefers-reduced-motion: reduce)').matches)return
  const arrival=element.animate([{opacity:.84},{opacity:1}],{
   id:'easphub-page-arrival',duration:135,easing:getComputedStyle(element).getPropertyValue('--ea-ease').trim()||'ease-out',
  })
  return ()=>arrival.cancel()
 },[destination])
 useEffect(()=>{
  if(!restorePosition.current||view==='plan')return
  restorePosition.current=false
  const previous=listPosition.current
  const frame=requestAnimationFrame(()=>{
   window.scrollTo(0,previous.scroll)
   document.getElementById(previous.focusId)?.focus({preventScroll:true})
  })
  return()=>cancelAnimationFrame(frame)
 },[view])
 const loadEpoch=useRef(0)
 useEffect(()=>{if(!eaNavOpen)return;const dismiss=(e:KeyboardEvent)=>{if(e.key==='Escape'){setEaNavOpen(false);document.getElementById('ea-nav-toggle')?.focus()}};window.addEventListener('keydown',dismiss);return()=>window.removeEventListener('keydown',dismiss)},[eaNavOpen])
 useEffect(()=>{document.documentElement.dataset.eaMode=eaTheme;window.localStorage.setItem('easphub.app.theme',eaTheme)},[eaTheme])
 const notify=useCallback((text:string,tone:FeedbackMessage['tone']='success')=>setToast(previous=>({id:(previous?.id??0)+1,text,tone})),[])
 const dismissToast=useCallback(()=>setToast(null),[])
 useEffect(()=>{setToast(null);setChosenPreview(undefined)},[user?.id])
 const fail=useCallback((e:any,showError:(message:string)=>void=setError)=>{showError(e.message||String(e));if(e.status===401){setLoginIntro(false);setSigningIn(false);setUser(null);setBatchId(null)}},[])
 const refreshInbox=useCallback(async():Promise<RefreshResult>=>{
  const epoch=++inboxEpoch.current
  inboxReading.current=true
  try{const next=await api<InboxPage>('/notification-inbox?size=5')
   if(epoch!==inboxEpoch.current)return 'superseded'
   setInboxPreview(next);setInboxReadError('');return 'success'
  }catch(e:any){
   if(epoch!==inboxEpoch.current)return 'superseded'
   if(e.status===401||e.status===403)setInboxPreview(null)
   fail(e,setInboxReadError);return 'error'
  }finally{if(epoch===inboxEpoch.current)inboxReading.current=false}
 },[fail])
 useEffect(()=>{
  if(!user)return
  const refresh=()=>{if(document.visibilityState==='visible'&&!inboxReading.current)refreshInbox()}
  const timer=window.setInterval(refresh,30000)
  document.addEventListener('visibilitychange',refresh)
  return ()=>{inboxEpoch.current++;inboxReading.current=false;window.clearInterval(timer);document.removeEventListener('visibilitychange',refresh)}
 },[user?.id,refreshInbox])
 async function load(waitForInbox=false):Promise<RefreshResult>{
  const epoch=++loadEpoch.current
  setRefresh(true)
  const inbox=refreshInbox()
  try{
   const [b,w]=await Promise.all([api('/batches'),api('/warehouses')])
   if(epoch!==loadEpoch.current)return 'superseded'
   setBatches(b);setWarehouses(w);setPlanReadError('')
   const result=waitForInbox?await inbox:'success'
   return epoch===loadEpoch.current?result:'superseded'
  }catch(e){
   if(epoch!==loadEpoch.current)return 'superseded'
   fail(e,setPlanReadError);return 'error'
  }finally{
   if(epoch===loadEpoch.current){setRefresh(false);setOpeningWorkspace(false);setSigningIn(false)}
  }
 }
 useEffect(()=>{api('/session-state').then(r=>{setUser(r.user);setCsrf(r.csrf)}).catch(()=>{}).finally(()=>setChecking(false))},[])
 useEffect(()=>{
  if(user){load();return}
  loadEpoch.current++;setRefresh(false);setInboxPreview(null);setBatches([]);setWarehouses([])
  setPlanReadError('');setInboxReadError('')
 },[user?.id])
 useEffect(()=>{if(!unsaved)return;const block=(e:BeforeUnloadEvent)=>{e.preventDefault();e.returnValue=''};window.addEventListener('beforeunload',block);return()=>window.removeEventListener('beforeunload',block)},[unsaved])
 useEffect(()=>{
  if(!user?.id||checking)return
  const url=new URL(window.location.href),id=url.searchParams.get('plan')
  if(!id||!/^[0-9a-f]{32}$/.test(id))return
  const section=url.searchParams.get('section'),round=url.searchParams.get('round')
  const destination=(section==='released'||section==='returned')&&round&&/^[0-9a-f]{32}$/.test(round)?{section,round} as PlanDestination:null
  for(const key of ['plan','section','round'])url.searchParams.delete(key)
  window.history.replaceState(window.history.state,'',url.pathname+url.search+url.hash)
  openBatch(id,true,destination)
 },[user?.id,checking])
 const admin=user?.roles.includes('ADMIN')
 const reviewer=hasReviewRole(user?.roles??[])
 const planner=canPlan(user?.roles??[])
 function leave(){return !unsaved||window.confirm(systemText("有未保存的修改，放弃并离开？"))}
 function nav(name:string,filter='all',keepScope=false,confirmed=false){
  if(name!==view&&!confirmed&&!leave())return
  setEaNavOpen(false)
  document.getElementById('ea-account-menu')?.removeAttribute('open')
  if(name!==view){setChosenPreview(undefined);setUnsaved(false);restorePosition.current=false;window.scrollTo({top:0,behavior:'instant'})}
  if(!keepScope){setScopeWarehouse('');setFromDay('');setToDay('');setScopePeriod('')}
  setView(name);setBatchId(null);setError('');setSearch('');setState(filter)
  if(['home','history','plans'].includes(name))void load()
 }
 function openBatch(id:string,confirmed=false,destination:PlanDestination|null=null){
  if(view==='plan'&&batchId===id)return true
  if(!confirmed&&!leave())return false
  if(view!=='plan'){
   setPlanOrigin(view)
   listPosition.current={scroll:window.scrollY,focusId:document.activeElement?.id||''}
  }
  setEaNavOpen(false);setUnsaved(false);setPlanDestination(destination);setBatchId(id);setView('plan');setError('')
  window.scrollTo(0,0)
  return true
 }
 function backToList(){
  restorePosition.current=true
  setUnsaved(false);setBatchId(null);setError('');setView(planOrigin)
  load()
 }
 async function openNote(note:InboxItem){
  if(!leave())return
  try{await api('/notifications/'+note.id+'/seen',{});openBatch(note.batch_id,true);refreshInbox()}
  catch(e){fail(e);refreshInbox()}
 }

 async function logout(){if(!leave())return;void flushUsage();try{await api('/sessions/current',undefined,'DELETE');loadEpoch.current++;setUser(null);setUnsaved(false);setBatchId(null);setView('home')}catch(e){fail(e)}}
 if(checking||!user||(openingWorkspace&&view!=='plan')||loginIntro)return <>
  {!checking&&(!user||signingIn)&&<div hidden={showBrand}><Login busy={signingIn} onBusy={setSigningIn} languageControl={<LanguageSwitcher/>} passwordChangedFor={passwordChangedFor} eaTheme={eaTheme} onThemeChange={()=>setEaTheme(eaTheme==='light'?'dark':'light')} onLogin={(u,accountPassword)=>{setLoginIntro(true);setOpeningWorkspace(true);setPasswordChangedFor('');loadEpoch.current++;setBatches([]);setInboxPreview(null);setInboxFilters(defaultInbox);setWarehouses([]);setView('home');setBatchId(null);setScopeWarehouse('');setFromDay('');setToDay('');setUnsaved(false);setNewOpen(false);setPasswordOpen(accountPassword?'account-password':false);setScopePeriod('');setPlanOrigin('plans');setEaNavOpen(false);setSearch('');setState('all');setUser(u);setError('')}}/></div>}
  {showBrand&&<BrandLoading theme={eaTheme} onComplete={loginIntro?finishLoginIntro:undefined}/>}
 </>
 const scopeRows=batches.filter(b=>(!scopeWarehouse||b.warehouse===scopeWarehouse)&&(!fromDay||localDay(b.updated_at)>=fromDay)&&(!toDay||localDay(b.updated_at)<=toDay))
 const scoped=scopePeriod?scopeRows.filter(b=>b.period===scopePeriod):scopeRows
 const archive=(b:any)=>(completedStates.includes(b.state)||b.state==='VOID')
 const periodOptions=new Map<string,{label:string;start:string}>()
 for(const batch of batches){
  if((scopeWarehouse&&batch.warehouse!==scopeWarehouse)||(view==='history'&&!archive(batch)))continue
  periodOptions.set(batch.period,{label:periodLabel(batch.period,batch.period_info?.label),start:batch.period_info?.start||batch.period})
 }
 const periods=[...periodOptions.entries()].sort(([a,x],[b,y])=>y.start.localeCompare(x.start)||b.localeCompare(a))
 const current=scoped.filter(b=>!archive(b))
 const canReview=(b:any)=>reviewer&&b.owner!==user.id&&(!b.reviewer_id||b.reviewer_id===user.id)&&['SUBMITTED','IN_REVIEW'].includes(b.state)
 const canEdit=(b:any)=>planner&&b.owner===user.id&&['DRAFT','RETURNED'].includes(b.state)
 const isPending=(b:any)=>canReview(b)||canEdit(b)
 const pending=scoped.filter(isPending)
 const taskCount=reviewer||planner?pending.length:current.length
 const returnedCount=scoped.filter(b=>b.state==='RETURNED').length
 const planUnit=(n:number)=>tr('份计划',n===1?'plan':'plans')
 const closed=scoped.filter(b=>completedStates.includes(b.state))
 const priority=(b:any)=>canReview(b)?0:canEdit(b)?(b.state==='RETURNED'?1:2):3
 const hasWorkQueue=planner||reviewer
 const baseList=view==='history'?scoped.filter(archive):view==='home'?(hasWorkQueue?pending:current):scoped
 const homeStates=hasWorkQueue?[...(planner?['DRAFT','RETURNED']:[]),...(reviewer?['SUBMITTED','IN_REVIEW']:[])]:['DRAFT','SUBMITTED','IN_REVIEW','RETURNED']
 const closedFilters=completedStates.filter(value=>value!=='PARTIALLY_APPROVED'||state===value||scoped.some(b=>b.state===value))
 const awaitingWarehouse=user.warehouses.length===0
 const listFilterActive=!!(search.trim()||state!=='all'||scopeWarehouse||scopePeriod||fromDay||toDay)
 function clearFilters(){setSearch('');setState('all');setScopeWarehouse('');setScopePeriod('');setFromDay('');setToDay('')}
 const matchesState=(b:any)=>state==='all'||(state==='pending'?isPending(b):state==='active'?!archive(b):state==='completed'?completedStates.includes(b.state):b.state===state)
 const visible=baseList.filter(b=>matchesState(b)&&[b.title,b.number,b.warehouse_name,warehouseName(b.warehouse_name)].join(' ').toLowerCase().includes(search.trim().toLowerCase())).sort((a,b)=>{
  if(view==='history')return b.updated_at.localeCompare(a.updated_at)
  return priority(a)-priority(b)||(canReview(a)?a.updated_at.localeCompare(b.updated_at):b.updated_at.localeCompare(a.updated_at))
 })
 const previewId=chosenPreview===null?null:visible.find(b=>b.id===chosenPreview)?.id??visible.find(b=>b.summary.total>0)?.id??visible[0]?.id
 const platformUrl=easphubPlatformUrl(eaTheme)
 const plansLabel=systemText(reviewer?'计划复审':'计划列表')
 const section=view==='plan'?planOrigin:view
 const sectionName=section==='catalogs'?tr('分类清单','Classification lists'):section==='myUsage'?tr('我的工作记录','My work records'):section==='teamUsage'?tr('团队工作记录','Team work records'):systemText(section==='history'?'历史记录':section==='plans'?plansLabel:section==='data'?'数据中心':section==='rules'?'审核标准':section==='accounts'?'人员与权限':section==='inbox'?'通知中心':'工作台')
 return <WarehouseCatalog.Provider value={warehouses}><div ref={sidebar.shellRef} style={sidebar.width?{'--plan-sidebar-user-width':sidebar.width+'px'} as CSSProperties:undefined}
   className={'app-shell'+(eaNavOpen?' ea-sidebar-open':'')+(sidebar.collapsed?' sidebar-collapsed':'')}>
  {showRefreshProgress&&<div className="brand-wait-track shell-read-progress" aria-hidden="true"/>}
  <button className="ea-nav-backdrop" hidden={!eaNavOpen} type="button" aria-label={systemText("关闭导航")} onClick={()=>{setEaNavOpen(false);document.getElementById('ea-nav-toggle')?.focus()}}/><header className="main-nav" id="ea-app-navigation"><a className="brand" href="#" onClick={e=>{e.preventDefault();nav('home')}}><span className="ea-platform-logo" role="img" aria-label="EASPhub"/></a><div className="ea-app-identity"><ClipboardCheck size={18}/><div><strong>{systemText("计划审核")}</strong></div></div>
   <nav aria-label={systemText("主导航")}><button className={section==='home'?'active':''} aria-current={section==='home'?'page':undefined} onClick={()=>nav('home')}><LayoutDashboard size={17}/>{systemText("工作台")}</button><button className={section==='plans'?'active':''} aria-current={section==='plans'?'page':undefined} onClick={()=>nav('plans')}><ClipboardCheck size={17}/>{plansLabel}</button><button className={section==='history'?'active':''} aria-current={section==='history'?'page':undefined} onClick={()=>nav('history')}><History size={17}/>{systemText("历史记录")}</button>{planner&&<button className={section==='myUsage'?'active':''} aria-current={section==='myUsage'?'page':undefined} onClick={()=>nav('myUsage')}><ChartColumn size={17}/>{tr('我的工作记录','My work records')}</button>}{reviewer&&<ManagementMenu key={user.id} owner={user.id}><div className="dropdown"><button aria-current={section==='data'?'page':undefined} onClick={()=>nav('data')}><Database size={15}/>{systemText("数据中心")}</button><button aria-current={section==='rules'?'page':undefined} onClick={()=>nav('rules','all',true)}><SlidersHorizontal size={15}/>{systemText("审核标准")}</button><button aria-current={section==='catalogs'?'page':undefined} onClick={()=>nav('catalogs')}><Layers3 size={15}/>{tr('分类清单','Classification lists')}</button>{admin&&<button aria-current={section==='accounts'?'page':undefined} onClick={()=>nav('accounts')}><Users size={15}/>{systemText("人员与权限")}</button>}{admin&&<button aria-current={section==='teamUsage'?'page':undefined} onClick={()=>nav('teamUsage')}><ChartColumn size={15}/>{tr('团队工作记录','Team work records')}</button>}</div></ManagementMenu>}</nav>
   <div className="nav-right">{platformUrl && <a className="platform-back" href={platformUrl}>{systemText("← EASPhub 工作台")}</a>}<PersonalAccount key={user.id} user={user} onProfileChange={setProfileOpen} onUsage={planner?()=>nav('myUsage'):undefined} onPassword={()=>setPasswordOpen('manual')} onLogout={logout}
    onUpdate={updated=>{setUser((current:any)=>current?.id===updated.id?updated:current);notify(tr('头像已更新','Avatar updated'))}}/></div>
  </header>
  {!sidebar.collapsed&&<SidebarResize shellRef={sidebar.shellRef} onCommit={sidebar.saveWidth}/>}
  <div className="ea-topbar"><button type="button" className="sidebar-collapse" aria-label={sidebar.collapsed?systemText("展开侧栏"):systemText("收起侧栏")} title={sidebar.collapsed?systemText("展开侧栏"):systemText("收起侧栏")} aria-controls="ea-app-navigation" aria-expanded={!sidebar.collapsed} onClick={sidebar.toggle}>{sidebar.collapsed?<PanelLeftOpen size={18}/>:<PanelLeftClose size={18}/>}</button><button type="button" id="ea-nav-toggle" className="ea-nav-toggle" aria-label={systemText("打开应用导航")} aria-controls="ea-app-navigation" aria-expanded={eaNavOpen} onClick={()=>setEaNavOpen(!eaNavOpen)}><Menu size={20}/></button><div className="ea-topbar__crumb"><span>{systemText("工作空间")}</span><span aria-hidden="true">/</span><span>{systemText("计划审核")}</span><span aria-hidden="true">/</span><strong>{sectionName}</strong></div><div className="ea-topbar__actions"><LanguageSwitcher/><button type="button" className="inbox-bell" aria-current={section==='inbox'?'page':undefined} aria-label={tr('通知中心，未读 '+(inboxPreview?.counts.unread??0)+' 条','Notifications, '+(inboxPreview?.counts.unread??0)+' unread')} title={systemText("通知中心")} onClick={()=>nav('inbox')}><Bell size={18}/>{!!inboxPreview?.counts.unread&&<b>{inboxPreview.counts.unread>99?'99+':inboxPreview.counts.unread}</b>}</button><ThemeSwitch theme={eaTheme} onChange={()=>setEaTheme(eaTheme==='light'?'dark':'light')}/></div></div>
  <main ref={main} className="main-content">
   <Suspense fallback={<Busy/>}>
   {(error||planReadError||inboxReadError)&&<div className="dismiss-notice"><Notice message={error||planReadError||inboxReadError} tone="error"/><button onClick={()=>{if(error)setError('');else if(planReadError)setPlanReadError('');else setInboxReadError('')}} aria-label={systemText("关闭提示")}>×</button></div>}
   {view==='plan'&&batchId?<PlanView key={batchId} batchId={batchId} initialVersion={batches.find(b=>b.id===batchId)?.current_id} planDestination={planDestination} user={user} backLabel={tr('返回'+sectionName,'Back to '+sectionName)} onBack={backToList} onUpdate={load} notify={notify} onDirty={setUnsaved} onOpenBatch={id=>openBatch(id,true)}/>:
    view==='inbox'?<NotificationCenter admin={admin} filters={inboxFilters} onFilter={setInboxFilters} warehouses={warehouses} onOpen={openNote} onChanged={refreshInbox}/>:view==='data'?<DataCenter warehouses={warehouses} notify={notify} user={user}/>:
    reviewer&&view==='catalogs'?<CatalogCenter onDirty={setUnsaved} notify={notify}/>:view==='rules'?<RuleCenter warehouses={warehouses} warehouse={scopeWarehouse} notify={notify} user={user} onDirty={setUnsaved}/>:
    (view==='myUsage'||(admin&&view==='teamUsage'))?<UsageInsights key={view} scope={view==='myUsage'?'me':'team'} user={user} warehouses={warehouses} onLocate={(id,round,code)=>openBatch(id,false,{section:'material',round,code})}/>:view==='accounts'?<Accounts warehouses={warehouses} notify={notify} user={user}/>:
    <>
     <div className="page-heading"><div><h1>{view==='history'?systemText("历史记录"):view==='plans'?plansLabel:systemText("计划工作台")}</h1></div><div className="actions"><RefreshButton key={view} label={systemText("刷新计划")} pending={refresh} onRefresh={()=>load(true)}/>{planner&&<button data-usage-target="create" className="primary" disabled={!warehouses.length} onClick={()=>setNewOpen(true)}><Plus size={17}/>{systemText("新建计划")}</button>}</div></div>
     <div className="scope-controls">
      <span>{view==='home'?systemText("统计范围"):systemText("仓库")}</span><WarehouseSelect aria-label={systemText("统计仓库")} value={scopeWarehouse} onChange={e=>{setScopeWarehouse(e.target.value);setScopePeriod('')}}><option value="">{systemText("全部授权仓库")}</option>{warehouses.map(w=><option key={w.code} value={w.code}>{warehouseName(w.name)}</option>)}</WarehouseSelect>
      {view!=='home'&&<label>{systemText("计划周期")}<select aria-label={systemText("筛选计划周期")} value={scopePeriod} onChange={e=>setScopePeriod(e.target.value)}><option value="">{systemText("全部周期")}</option>{periods.map(([value,period])=><option key={value} value={value}>{period.label}</option>)}</select></label>}
      <label>{systemText("更新日期")}<input aria-label={systemText("开始日期")} type="date" value={fromDay} max={toDay||undefined} onChange={e=>setFromDay(e.target.value)}/></label><span>{systemText("至")}</span><input aria-label={systemText("结束日期")} type="date" min={fromDay} value={toDay} onChange={e=>setToDay(e.target.value)}/>
      {(scopeWarehouse||fromDay||toDay||scopePeriod)&&<button className="text-button" onClick={()=>{setScopeWarehouse('');setFromDay('');setToDay('');setScopePeriod('')}}>{systemText("重置范围")}</button>}
     </div>{view==='home'&&<div className="stats-strip"><button onClick={()=>nav('plans',reviewer||planner?'pending':'active',true)}><span className="stat-icon rose"><ClipboardCheck size={21}/></span><div><small>{reviewer&&!planner?systemText("等待复审"):reviewer||planner?systemText("待我处理"):systemText("进行中")}</small><strong>{taskCount}<em>{planUnit(taskCount)}</em></strong></div><ArrowUpRight size={16}/></button><button onClick={()=>nav('plans','RETURNED',true)}><span className="stat-icon coral"><History size={21}/></span><div><small>{systemText("退回修改")}</small><strong>{returnedCount}<em>{planUnit(returnedCount)}</em></strong></div><ArrowUpRight size={16}/></button><button onClick={()=>nav('history','completed',true)}><span className="stat-icon teal"><CheckCircle2 size={21}/></span><div><small>{systemText("已完成审核")}</small><strong>{closed.length}<em>{planUnit(closed.length)}</em></strong></div><ArrowUpRight size={16}/></button><div><span className="stat-icon blue"><Layers3 size={21}/></span><div><small>{systemText("授权仓库")}</small><strong>{warehouses.length}<em>{tr('个仓库',warehouses.length===1?'warehouse':'warehouses')}</em></strong></div></div></div>}
     <div className={view==='home'?'workspace-grid':''}><section className="panel"><div className="panel-heading"><div><h2>{view==='home'?(hasWorkQueue?systemText("我的待处理"):systemText("当前计划")):view==='history'?systemText("审核档案"):systemText("计划列表")}</h2><span>{visible.length} {planUnit(visible.length)}</span></div>{view==='home'&&<button className="text-button" onClick={()=>nav('plans','all',true)}>{systemText("全部计划")}<ArrowRight size={14}/></button>}</div>
      <div className="list-toolbar"><label className="search"><Search size={16}/><input aria-label={systemText("搜索计划名称、编号或仓库")} placeholder={systemText("搜索计划名称、编号或仓库")} value={search} onChange={e=>setSearch(e.target.value)}/></label><select aria-label={systemText("筛选计划状态")} value={state} onChange={e=>setState(e.target.value)}><option value="all">{systemText("全部状态")}</option>{view==='plans'&&hasWorkQueue&&<option value="pending">{systemText("待我处理")}</option>}{view==='plans'&&<option value="active">{systemText("进行中")}</option>}{view==='history'&&<option value="completed">{systemText("已完成审核")}</option>}{(view==='history'?[...closedFilters,'VOID']:view==='home'?homeStates:['DRAFT','SUBMITTED','IN_REVIEW','RETURNED',...closedFilters,'VOID']).map(s=><option key={s} value={s}>{planStateLabel(s)}</option>)}</select></div>
      {visible.length?<div className="table-scroll plan-queue-scroll"><table className="batch-table">
       <thead><tr><th>{systemText("计划 / 仓库")}</th><th>{systemText("状态")}</th><th>{reviewer&&view!=='history'?systemText("未复审"):systemText("计划行")}</th><th>{systemText("需关注")}</th><th>{systemText("更新时间")}</th><th/></tr></thead>
       <tbody>{visible.map(b=>{
        const expanded=b.id===previewId
        return <Fragment key={b.id}><tr className={expanded?'overview-selected':undefined}>
         <td><button id={'plan-title-'+b.id} className="row-link" onPointerEnter={preparePlanView} onFocus={preparePlanView} onClick={()=>openBatch(b.id)}>{b.title}</button>
          <small><WarehouseLabel code={b.warehouse} name={b.warehouse_name}/> <span>·</span> {b.number} <span>·</span> {periodLabel(b.period,b.period_info?.label)}</small></td>
         <td><Badge value={b.state} label={b.state==='SUBMITTED'?systemText("待领取"):planStateLabel(b.state)}/>{b.reviewer_name&&<small>{b.reviewer_name}</small>}{b.state==='IN_REVIEW'&&!b.reviewer_id&&<small>{systemText("待领取")}</small>}</td>
         <td className="mono">{reviewer&&view!=='history'?(['SUBMITTED','IN_REVIEW'].includes(b.state)?Math.max(0,b.summary.total-b.summary.reviewed):'—'):b.summary.total}</td>
         <td><span className={b.summary.attention?'attention-count mono':'mono'}>{b.summary.attention}</span></td><td className="muted">{date(b.updated_at)}</td>
         <td><div className="plan-queue-actions"><button type="button" className="plan-preview-toggle" id={'preview-toggle-'+b.id} aria-expanded={expanded} aria-controls={expanded?'overview-'+b.id:undefined}
          aria-label={tr('计划概览，','Plan overview, ')+b.title} onClick={()=>setChosenPreview(expanded?null:b.id)}><ChartColumn size={14}/>{tr('概览','Overview')}<ChevronDown size={12}/></button>
          <button id={'plan-action-'+b.id} className="text-button" onPointerEnter={preparePlanView} onFocus={preparePlanView} onClick={()=>openBatch(b.id)}>{canReview(b)?(b.reviewer_id?systemText("继续复审"):systemText("查看并领取")):canEdit(b)?systemText("继续编辑"):systemText("查看")}<ArrowRight size={14}/></button></div></td>
        </tr>{expanded&&<tr className="batch-overview-row"><td colSpan={6} id={'overview-'+b.id}>
          <PlanOverview key={b.current_id} version={b.current_id} round={b.version} revision={b.revision} state={b.state}
           onLocate={row=>openBatch(b.id,false,{section:'material',round:row.version_id,code:row.code})}/>
        </td></tr>}</Fragment>
       })}</tbody></table></div>:<Empty title={awaitingWarehouse?tr('尚未分配仓库','No warehouse assigned yet'):listFilterActive?systemText("没有符合条件的计划"):view==='history'?systemText("暂无审核档案"):view==='home'&&hasWorkQueue?systemText("暂无待处理计划"):systemText("暂无计划")}>{awaitingWarehouse?<span>{tr('请联系管理员分配仓库权限。','Ask your administrator to assign you a warehouse.')}</span>:listFilterActive?<button className="text-button" onClick={clearFilters}>{systemText("清除筛选")}</button>:planner&&view!=='history'&&<button data-usage-target="create" className="secondary" disabled={!warehouses.length} onClick={()=>setNewOpen(true)}><Plus size={16}/>{systemText("新建计划")}</button>}</Empty>}
     </section>{view==='home'&&<NotificationPreview data={inboxPreview} onOpen={openNote} onAll={()=>nav('inbox')}/>}</div>
    </>}
   </Suspense>
  </main><footer><span><i className="live-dot"/>{systemText("EASP Hub · 计划业务提效")}</span><span>v2.1.0</span></footer>
  <ActionFeedback message={toast} onDismiss={dismissToast}/>
  {newOpen&&<NewPlan warehouses={warehouses} initialWarehouse={scopeWarehouse} onClose={()=>setNewOpen(false)} onCreated={b=>{setNewOpen(false);load();openBatch(b.id)}}/>}

  {passwordOpen&&<Password username={user.username} accountPassword={passwordOpen==='account-password'} beforeSubmit={leave} onClose={()=>setPasswordOpen(false)} onDone={()=>{setPasswordOpen(false);loadEpoch.current++;setUnsaved(false);setPasswordChangedFor(user.username);setUser(null)}}/>}
 </div></WarehouseCatalog.Provider>
}

function Login({onLogin,eaTheme,onThemeChange,passwordChangedFor,languageControl,busy,onBusy}:{languageControl?:import('react').ReactNode;passwordChangedFor:string;onLogin:(u:any,accountPassword:boolean)=>void;eaTheme:'light'|'dark';onThemeChange:()=>void;busy:boolean;onBusy:(value:boolean)=>void}) {
 const [username,setUsername]=useState(passwordChangedFor),[password,setPassword]=useState('')
 const [showPassword,setShowPassword]=useState(false),[error,setError]=useState('')
 const passwordInput=useRef<HTMLInputElement>(null)
 useEffect(()=>{if(error&&!busy)passwordInput.current?.focus()},[error,busy])
 async function enter(event:FormEvent) {
  event.preventDefault()
  if(busy||!username.trim()||!password)return
  onBusy(true);setError('')
  try {
   const result=await api('/sessions',{username:username.trim(),password})
   setCsrf(result.csrf);onLogin(result.user,password===result.user.username)
  } catch(e:any) { setError(e.message);onBusy(false) }
 }
 return <div className="sign-in">
  <header className="sign-in__header">
   <img className="sign-in__wordmark" src={eaTheme==='dark'?wordmarkDark:wordmarkLight} alt="EASPhub" width="976" height="300"/>
   <div className="sign-in__tools">{languageControl}<ThemeSwitch theme={eaTheme} onChange={onThemeChange}/></div>
  </header>
  <main className="sign-in__main">
   <div className="sign-in__panel">
    <div className="sign-in__cover">
     <div className="sign-in__art" aria-hidden="true">
      <div className="sign-in__drawing"><span className="sign-in__projection"/>
       <img src={eaTheme==='dark'?cubeDark:cubeLight} alt="" width="512" height="512"/>
      </div>
     </div>
     <div className="sign-in__identity">
      <h1>{systemText('计划审核')}</h1>
      <p>{tr('欧洲备件数据及业务应用平台','Europe After-Sales Parts Hub')}</p>
     </div>
    </div>
    <section className="sign-in__workspace" aria-labelledby="sign-in-heading">
     <form className="sign-in__form" onSubmit={enter} aria-busy={busy}>
      <h2 id="sign-in-heading">{systemText("账号登录")}</h2>
      {passwordChangedFor&&<Notice tone="success" message={systemText("密码已更新，请用新密码登录。")}/>}
      <div className="sign-in__field">
       <label htmlFor="sign-in-account">{systemText("账号")}</label>
       <div className="sign-in__input"><UserRound aria-hidden="true" size={18}/>
        <input id="sign-in-account" name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} required value={username} onChange={e=>setUsername(e.target.value)} />
       </div>
      </div>
      <div className="sign-in__field">
       <label htmlFor="sign-in-password">{systemText("密码")}</label>
       <div className="sign-in__input"><LockKeyhole aria-hidden="true" size={18}/>
        <input ref={passwordInput} id="sign-in-password" name="password" type={showPassword?'text':'password'} autoComplete="current-password" autoCapitalize="none" spellCheck={false} required value={password} onChange={e=>setPassword(e.target.value)}/>
        <button type="button" className="sign-in__reveal" aria-label={showPassword?tr('隐藏密码','Hide password'):tr('显示密码','Show password')} aria-pressed={showPassword} onClick={()=>setShowPassword(!showPassword)}>{showPassword?<EyeOff size={18}/>:<Eye size={18}/>}</button>
       </div>
      </div>
      {error&&<Notice message={systemText(error)} tone="error"/>}
      <button type="submit" className="primary sign-in__submit" disabled={busy}>{busy?tr('正在登录…','Signing in…'):tr('登录','Sign in')}<ArrowRight size={17} aria-hidden="true"/></button>
      <details className="usage-disclosure"><summary>{tr('使用统计说明','About usage statistics')}</summary><p>{tr('工作记录来自计划提交、复审和放行。管理员可看授权市场的团队记录。页面访问次数单独汇总。','Work records are based on submissions, reviews and releases. Administrators can view team records for their markets. Page visits are counted separately.')}</p></details>
     </form>
    </section>
   </div>
  </main>
 </div>
}
function ThemeSwitch({theme,onChange}:{theme:'light'|'dark';onChange:()=>void}){
 return <button className="ea-theme-toggle" type="button" role="switch" aria-checked={theme==='dark'} aria-label={systemText('深色外观')} onClick={onChange}>
  <span className="ea-theme-track" aria-hidden="true"><span className="ea-theme-thumb"/><span className="ea-theme-day"><Sun size={15}/></span><span className="ea-theme-night"><Moon size={15}/></span></span>
 </button>
}
function NewPlan({warehouses,initialWarehouse,onClose,onCreated}:{warehouses:any[];initialWarehouse:string;onClose:()=>void;onCreated:(b:any)=>void}){
 const [initial]=useState(()=>({
  warehouse:warehouses.some(w=>w.code===initialWarehouse)?initialWarehouse:warehouses.length===1?warehouses[0].code:'',
  title:defaultPlanTitle(localDay(new Date().toISOString()).slice(0,7)),period:localDay(new Date().toISOString()).slice(0,7),
 }))
 const [warehouse,setWarehouse]=useState(initial.warehouse),[snaps,setSnaps]=useState<any[]>([]),[snapshot,setSnapshot]=useState(''),[loadingSnaps,setLoadingSnaps]=useState(false),[reuse,setReuse]=useState(false),[title,setTitle]=useState(initial.title),[period,setPeriod]=useState(initial.period),[periodKind,setPeriodKind]=useState('month'),[titleEdited,setTitleEdited]=useState(false),[usePlan,setUsePlan]=useState(true),[busy,setBusy]=useState(false),[error,setError]=useState('')
 const dirty=warehouse!==initial.warehouse||title!==initial.title||period!==initial.period||periodKind!=='month'||!usePlan||!!snapshot
 const close=useFormExit(dirty,busy,onClose)
 useEffect(()=>{let active=true;setSnaps([]);setSnapshot('');setError('');if(!warehouse||!reuse){setLoadingSnaps(false);return}setLoadingSnaps(true);api('/snapshots?warehouse='+encodeURIComponent(warehouse)).then(r=>{if(active)setSnaps(r)}).catch(e=>{if(active)setError(e.message)}).finally(()=>{if(active)setLoadingSnaps(false)});return()=>{active=false}},[warehouse,reuse])
 async function create(e:FormEvent){e.preventDefault();if(busy||!warehouse||(snapshot&&!snaps.some(s=>s.id===snapshot&&(s.warehouse===warehouse||s.warehouse==='EUROPE'))))return;setBusy(true);setError('');try{const b=await api('/batches',{warehouse,snapshot_id:snapshot||null,title:title.trim(),period,use_snapshot_plan:!!snapshot&&usePlan});onCreated(b)}catch(e:any){setError(e.message)}finally{setBusy(false)}}
 return <Modal title={systemText("新建计划")} closeDisabled={busy} onClose={close}><form onSubmit={create} className="modal-body">{error&&<Notice message={error} tone="error"/>}<div className="form-grid"><label>{systemText("仓库")}<WarehouseSelect value={warehouse} required disabled={busy} onChange={e=>{if(e.target.value!==warehouse){setWarehouse(e.target.value);setSnapshot('');setSnaps([])}}}><option value="">{systemText("请选择仓库")}</option>{warehouses.map(w=><option key={w.code} value={w.code}>{warehouseName(w.name)}</option>)}</WarehouseSelect></label><label>{systemText("周期")}<select value={periodKind} disabled={busy} onChange={e=>{const kind=e.target.value;const next=kind==='week'?currentWeek():localDay(new Date().toISOString()).slice(0,7);setPeriodKind(kind);setPeriod(next);if(!titleEdited)setTitle(defaultPlanTitle(next))}}><option value="month">{systemText("按月")}</option><option value="week">{systemText("按周")}</option></select></label><label>{systemText("计划周期")}<input type={periodKind} value={period} disabled={busy} onChange={e=>{const next=e.target.value;setPeriod(next);if(!titleEdited&&next)setTitle(defaultPlanTitle(next))}} required/>{periodKind==='week'&&<small>{weekLabel(period)}</small>}</label></div><label>{systemText("计划名称")}<input value={title} disabled={busy} onChange={e=>{setTitle(e.target.value);setTitleEdited(true)}} maxLength={120} required/></label><details className="reuse-data" onToggle={e=>{setReuse(e.currentTarget.open);if(!e.currentTarget.open)setSnapshot('')}}><summary>{systemText("使用已有仓库数据（选填）")}</summary><SnapshotPicker label={systemText("仓库快照")} required={false} snapshots={snaps} value={snapshot} onChange={setSnapshot} disabled={busy||!warehouse} loading={loadingSnaps} emptyText={systemText("暂不关联")} noDataText={warehouse?systemText("本仓暂无快照，可直接创建"):systemText("请先选择仓库")}/>
 {snapshot&&<label className="check-row"><input type="checkbox" disabled={busy} checked={usePlan} onChange={e=>setUsePlan(e.target.checked)}/><span>{systemText("带入快照计划")}</span></label>}</details>
 <div className="modal-actions"><button type="button" className="secondary" disabled={busy} onClick={close}>{systemText("取消")}</button><button className="primary" disabled={busy||!warehouse||!title.trim()||!period}>{busy?systemText("正在创建…"):systemText("创建计划")}<ArrowRight size={16}/></button></div></form></Modal>
}
function Password({username,accountPassword,beforeSubmit,onClose,onDone}:{username:string;accountPassword:boolean;beforeSubmit:()=>boolean;onClose:()=>void;onDone:()=>void}){
 const [old,setOld]=useState(''),[next,setNext]=useState(''),[error,setError]=useState(''),[saving,setSaving]=useState(false)
 const close=useFormExit(!!(old||next),saving,onClose)
 async function save(e:FormEvent){
  e.preventDefault()
  if(saving)return
  if(next===username){setError('新密码不能与登录账号相同');return}
  if(old===next){setError('新密码与当前密码相同');return}
  if(!beforeSubmit())return
  setSaving(true);setError('')
  try{await api('/password',{current_password:old,password:next});onDone()}catch(e:any){setError(e.message)}finally{setSaving(false)}
 }
 return <Modal title={systemText("修改密码")} closeDisabled={saving} onClose={close}><form className="modal-body" data-usage-private onSubmit={save} inert={saving||undefined}>
  {error&&<Notice message={systemText(error)} tone="error"/>}
  {accountPassword&&<Notice tone="warn" message={systemText("当前密码与账号相同，建议换成专用密码。")}/>}
  <label>{systemText("登录账号")}<input type="text" readOnly name="username" autoComplete="username" value={username}/></label>
  <label>{systemText("当前密码")}<input type="password" name="current-password" autoComplete="current-password" value={old} onChange={e=>setOld(e.target.value)} required/></label>
  <PasswordField label={systemText("新密码")} required value={next} onChange={setNext} hint={systemText("6–200 位，保存后请用新密码重新登录。")}/>
  <div className="modal-actions"><button type="button" className="secondary" disabled={saving} onClick={close}>{systemText("取消")}</button><button className="primary" disabled={saving}>{systemText("保存新密码")}</button></div>
 </form></Modal>
}
