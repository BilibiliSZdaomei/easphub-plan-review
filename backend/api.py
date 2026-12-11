import mimetypes
import json
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal
from collections import defaultdict
import os
import time
import uuid
from fastapi import APIRouter, FastAPI, Depends, Query, Request, Response, HTTPException
from fastapi.responses import RedirectResponse, FileResponse, JSONResponse
from .http_compression import BuildAssets, PlanReadRoute
from pydantic import BaseModel, Field, ConfigDict, ValidationError
from sqlalchemy import select, delete, text, func
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm.exc import StaleDataError
from sqlalchemy.orm import aliased, defer, load_only
from sqlalchemy.exc import IntegrityError
from .db import *
from .auth import login, public_user, authenticate, hash_token, role, scope, password_change
from .personas import SOURCE as AVATAR_SOURCE, REVISION as AVATAR_REVISION, PresetChoice, CustomChoice
from .api_common import context, once
from .audit_identity import action_role, actor_display, actor_name
from .roles import has_role
from .demo import seed_demo
from .jobs import start_workers, FILES
from .governance import apply_governance
from . import services as svc
from . import review_ledger, releases
from . import plan_overview, part_volumes, snapshot_scope
from .version_rows import cached_rows
from .table_query import query_items, table_item, column_choices, review_group_progress, COLUMNS
from .review_columns import review_columns
from .adapters import MAX_ROWS
from .exceptions import approval_status, confirmation
from .settings import BASE_PATH, API_PREFIX, DEPLOY_ENV
from .health import readiness, UI_DIR
from .markets import EUROPE, MARKET_NAMES, market_key, ordered_warehouses

DEMO=os.environ.get('PLAN_REVIEW_DEMO','0')=='1'
if DEMO and DEPLOY_ENV!='local':
    raise RuntimeError('部署环境不允许载入测试账号或样例数据')
@asynccontextmanager
async def lifespan(app):
    init_db()
    if DEMO:
        with transaction() as db:seed_demo(db)
    workers=start_workers() if os.environ.get('PLAN_REVIEW_WORKER','1')=='1' else None
    yield
    if workers:
        workers[0].set()
        for t in workers[1]:t.join(timeout=2)

app=FastAPI(title='计划审核',version='2.6.0',lifespan=lifespan,docs_url=BASE_PATH+'/api/docs' if DEPLOY_ENV=='local' else None,openapi_url=BASE_PATH+'/api/openapi.json',redoc_url=None)
PREFIX=API_PREFIX
plan_reads=APIRouter(route_class=PlanReadRoute)

@app.middleware('http')
async def guards(request,call_next):
    rid=uuid.uuid4().hex[:12]
    if request.method not in ('GET','HEAD','OPTIONS'):
        origin=request.headers.get('origin')
        if origin:
            from urllib.parse import urlparse
            if urlparse(origin).netloc!=request.headers.get('host'):
                return JSONResponse({'detail':'不允许跨站请求'},403)
    length=request.headers.get('content-length')
    if length:
        if not length.isdigit():return JSONResponse({'detail':'请求长度无效'},400)
        if int(length)>(33 if request.url.path.endswith('/imports') else 21)*1024*1024:return JSONResponse({'detail':'请求超过文件大小限制'},413)
    token=REQUEST_ID.set(rid)
    try:
        response=await call_next(request)
    except Exception as exc:
        import logging
        logging.getLogger('uvicorn.error').error('request=%s method=%s path=%s failure=%s',rid,request.method,request.url.path,type(exc).__name__)
        response=JSONResponse({'detail':'服务处理失败，请联系管理员并提供请求编号 '+rid},500)
    finally:REQUEST_ID.reset(token)
    response.headers['X-Request-ID']=rid
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='same-origin'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' data:; font-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
    if '/api/' in request.url.path:response.headers['Cache-Control']='no-store'
    elif response.status_code in (200,206,304) and request.url.path.startswith(BASE_PATH+'/assets/'):
        # Vite fingerprints every file mounted under this path.
        response.headers['Cache-Control']='public, max-age=31536000, immutable'
    return response

@app.exception_handler(StaleDataError)
async def stale(request,exc):return JSONResponse({'detail':'内容已被其他操作更新，请刷新后重试'},409)
@app.exception_handler(IntegrityError)
async def conflict(request,exc):return JSONResponse({'detail':'该记录或操作已存在，请刷新后核对'},409)
@app.exception_handler(HTTPException)
async def business_error(request,exc):
    import logging
    detail=exc.detail
    reason=detail if isinstance(detail,str) else detail.get('message','业务校验未通过') if isinstance(detail,dict) else '请求参数校验失败'
    logging.getLogger('uvicorn.error').warning('request=%s path=%s status=%s reason=%s',REQUEST_ID.get(),request.url.path,exc.status_code,str(reason)[:240])
    return JSONResponse({'detail':detail},status_code=exc.status_code,headers=exc.headers)

@app.get(PREFIX+'/health')
def health():
    ready=readiness()
    return JSONResponse({'status':'ok' if ready else 'not_ready','app':'plan-review','version':'2.6.0','demo':DEMO,'database':engine.dialect.name},status_code=200 if ready else 503)

@app.get('/health/live')
def health_live():return {'status':'ok','app':'plan-review'}

@app.get('/health/ready')
def health_ready():
    ready=readiness()
    return JSONResponse({'status':'ok' if ready else 'not_ready','app':'plan-review'},status_code=200 if ready else 503)

@app.get(PREFIX+'/session-state')
def session_state(request:Request):
    with transaction() as db:
        try:user,session=authenticate(db,request)
        except HTTPException as exc:
            if exc.status_code!=401:raise
            return {'user':None,'csrf':'','demo':DEMO}
        return {'user':public_user(user),'csrf':session.csrf,'demo':DEMO}

class LoginBody(BaseModel):
    model_config=ConfigDict(extra='forbid')
    username:str=Field(min_length=1,max_length=80)
    password:str=Field(min_length=1,max_length=200)
attempts=defaultdict(list)

@app.post(PREFIX+'/sessions')
def sessions(body:LoginBody,request:Request,response:Response):
    key=(request.client.host if request.client else '',body.username)
    attempts[key]=[t for t in attempts[key] if t>time.time()-600]
    if len(attempts[key])>=8:raise HTTPException(429,'登录尝试过多，请十分钟后再试')
    attempts[key].append(time.time())
    with transaction() as db:
        user,token,csrf=login(db,body.username,body.password)
        audit(db,user,'登录')
        desktop_http=(DEPLOY_ENV=='local' and os.environ.get('PLAN_REVIEW_DESKTOP_LOOPBACK')=='1'
                      and request.url.scheme=='http' and request.client and request.client.host in ('127.0.0.1','::1'))
        response.set_cookie('plan_session',token,httponly=True,samesite='strict',secure=not (DEMO or desktop_http),max_age=28800,path=BASE_PATH)
        attempts.pop(key,None)
        return {'user':public_user(user),'csrf':csrf}

@app.get(PREFIX+'/me')
def me(request:Request,ctx=Depends(context,scope="function")):
    db,user=ctx;_,session=authenticate(db,request)
    return {'user':public_user(user),'csrf':session.csrf,'demo':DEMO}

@app.patch(PREFIX+'/profile/avatar')
def update_avatar(choice:PresetChoice|CustomChoice,ctx=Depends(context,scope="function")):
    db,user=ctx
    if isinstance(choice,PresetChoice) and choice.avatar_preset=='blank':
        db.execute(delete(UserAvatar).where(UserAvatar.user_id==user.id))
        db.expire(user,['avatar'])
        return public_user(user)
    if isinstance(choice,CustomChoice):
        preset,config='plan',choice.avatar_config.model_dump()
    else:
        preset,config=choice.avatar_preset,None
    values={'preset':preset,'source':AVATAR_SOURCE,'revision':AVATAR_REVISION,'config':config}
    # A single upsert keeps simultaneous first saves from creating duplicate preferences.
    if db.get_bind().dialect.name=='mysql':
        statement=mysql_insert(UserAvatar).values(user_id=user.id,**values).on_duplicate_key_update(**values)
    else:
        statement=sqlite_insert(UserAvatar).values(user_id=user.id,**values).on_conflict_do_update(
            index_elements=[UserAvatar.user_id],set_=values)
    db.execute(statement)
    return public_user(user)

@app.delete(PREFIX+'/sessions/current')
def logout(request:Request,response:Response,ctx=Depends(context,scope="function")):
    db,user=ctx;db.execute(delete(LoginSession).where(LoginSession.token_hash==hash_token(request.cookies.get('plan_session',''))))
    response.delete_cookie('plan_session',path=BASE_PATH);return {'ok':True}

@app.get(PREFIX+'/warehouses')
def warehouses(ctx=Depends(context,scope="function")):
    db,user=ctx
    allowed = db.scalars(select(Warehouse).where(Warehouse.code.in_(user.warehouses)))
    return [{'code': w.code, 'name': w.name, 'market': w.market,
             'market_name': MARKET_NAMES.get(market_key(w.market), w.market),
             'region': EUROPE if market_key(w.market) in MARKET_NAMES else None}
            for w in ordered_warehouses(allowed)]

@plan_reads.get(PREFIX+'/batches')
def batches(ctx=Depends(context,scope="function")):
    db,user=ctx
    reviewer=aliased(User)
    plans=(select(Batch,Version,User.name,Warehouse.name,reviewer).join(Version,Version.id==Batch.current_id)
           .join(User,User.id==Batch.owner).join(Warehouse,Warehouse.code==Batch.warehouse)
           .outerjoin(reviewer,reviewer.id==Version.reviewer_id)
           .options(defer(Version.items),load_only(reviewer.id,reviewer.active,reviewer.roles,reviewer.warehouses))
           .where(svc.visible_batch_filter(db,user)).order_by(Batch.updated_at.desc()))
    return [svc.batch_summary(b,v,owner,warehouse,svc.effective_assignment(b,v,assigned))
            for b,v,owner,warehouse,assigned in db.execute(plans)]

@app.post(PREFIX+'/batches')
def create_batch(data:dict,request:Request,ctx=Depends(context,scope="function")):
    db,user=ctx
    return once(db,user,request,data,lambda:svc.batch_json(db,svc.new_batch(db,user,data)),
                on_replay=lambda:scope(user,data.get('warehouse')))

@app.get(PREFIX+'/batches/{batch_id}')
def get_batch(batch_id:str,include_events:bool=True,ctx=Depends(context,scope="function")):
    db,user=ctx;batch=svc.batch_access(db,user,batch_id)
    result=svc.batch_json(db,batch)
    versions=select(Version.id,Version.seq,Version.state,Version.created_at,Version.submitted_at,Version.finalized_at)
    result['versions']=[dict(row) for row in db.execute(versions.where(Version.batch_id==batch.id).order_by(Version.seq.desc())).mappings()]
    has_split=any(v['state']==releases.SPLIT for v in result['versions'])
    result['released_count']=db.scalar(select(func.sum(Audit.detail['released_count'].as_integer())).where(
        Audit.batch_id==batch.id,Audit.action=='退回修改')) or 0 if has_split else 0
    counts=result['summary']
    if batch.state=='APPROVED' and counts['total']==counts.get('review_approved',0)+counts.get('review_exception',0):
        result['released_count']+=counts['total']
    events=select(Audit,User.name).outerjoin(User,User.id==Audit.user_id).where(Audit.batch_id==batch.id).order_by(Audit.created_at.desc(),Audit.id.desc())
    if not include_events:
        events=events.where(Audit.action=='退回修改').limit(1)
    result['events']=[{'action':a.action,'detail':{k:v for k,v in a.detail.items() if k not in ('line_statuses','handoff_rows','handoff_notes')},'at':a.created_at,'actor':actor or '系统','version_id':a.version_id}
                      for a,actor in db.execute(events)] if include_events or batch.state=='RETURNED' else []
    return result

@app.get(PREFIX+'/batches/{batch_id}/workflow')
def batch_workflow(batch_id:str,ctx=Depends(context,scope="function")):
    from .workflow_history import milestones
    db,user=ctx
    begin_report_snapshot(db)
    batch=svc.batch_access(db,user,batch_id)
    return {'items':milestones(db,batch)}

@plan_reads.get(PREFIX+'/versions/{version_id}/overview')
def version_overview(version_id:str, scope:Literal['plan','released']='plan',
                     missing_page:int=Query(0, ge=0, le=1000000), ctx=Depends(context,scope="function")):
    db,user=ctx
    begin_report_snapshot(db)
    batch,version=svc.version_access(db,user,version_id,lock=False,reuse_rows=True)
    result=plan_overview.overview(db,batch,version,scope,missing_page)
    result['can_fill']=bool(missing_page and has_role(user,'REVIEWER') and snapshot_scope.shared_access(db,user)[1])
    return result


class MissingVolume(BaseModel):
    code: str = Field(min_length=1, max_length=255)
    unit_cm3: str = Field(min_length=1, max_length=64)


@app.post(PREFIX+'/versions/{version_id}/missing-volume')
def fill_volume(version_id:str, data:MissingVolume, request:Request, ctx=Depends(context,scope="function")):
    db,user=ctx
    role(user,'REVIEWER')
    snapshot_scope.authorize(db,user,EUROPE,write=True)
    batch,version=svc.version_access(db,user,version_id,lock=False)
    key=part_volumes.material_key(data.code)
    svc.demand(any(part_volumes.material_key(r['input'].get('material_code'))==key for r in version.items),
               '物料不在该版本中',404)
    def save():
        amount=part_volumes.positive_volume(data.unit_cm3)
        svc.demand(amount is not None,'请填写有效的正数单件体积')
        day=plan_overview.valuation_date(version)
        svc.demand(not part_volumes.volumes_as_of(db,[key],day),'该物料已有体积，请刷新概览',409)
        db.add(PartVolume(material_key=key,effective_on=day,unit_cm3=part_volumes.serial(amount),source='manual'))
        try:
            db.flush()
        except IntegrityError:
            raise HTTPException(409,'该物料已有体积，请刷新概览') from None
        audit(db,user,'补录单件体积',batch.warehouse,batch.id,version.id,
              material_code=data.code,unit_cm3=part_volumes.serial(amount),effective_on=day.isoformat())
        return {'ok':True}
    return once(db,user,request,data.model_dump(),save,replay_conflicts=True)

@app.get(PREFIX+'/batches/{batch_id}/released.xlsx')
def released_materials(batch_id:str,lang:str='zh',version_id:str='',ctx=Depends(context,scope="function")):
    db,user=ctx
    batch=svc.batch_access(db,user,batch_id)
    workbook,seq=releases.packing_workbook(db,batch,lang,version_id)
    suffix=f'V{seq}' if seq else 'All'
    return Response(workbook,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition':f'attachment; filename="Released_{batch.number}_{suffix}.xlsx"','Cache-Control':'no-store'})

@app.get(PREFIX+'/versions/{version_id}/activity')
def version_activity(version_id:str,page:int=1,page_size:int=12,ctx=Depends(context,scope="function")):
    db,user=ctx
    batch,version=svc.version_access(db,user,version_id,lock=False)
    scope_filter=(Audit.batch_id==batch.id, Audit.version_id==version.id)
    total=db.scalar(select(func.count(Audit.id)).where(*scope_filter)) or 0
    size=min(30,max(1,page_size))
    page=min(max(page,1),max(1,(total+size-1)//size))
    events=(select(Audit,User.name).outerjoin(User,User.id==Audit.user_id).where(*scope_filter)
            .order_by(Audit.created_at.desc(),Audit.id.desc()).offset((page-1)*size).limit(size))
    items=[]
    for event,actor in db.execute(events):
        detail=event.detail or {}
        record={key:detail[key] for key in ('operation','reason','decision','rows','count','outcome','approved','rejected',
                'reviewed_approved','reviewed_rejected','reviewed_exception','unreviewed','batch_approved','exception_approved',
                'warning_rows','released_count','filtered','source_number','source_seq','material_codes','reviewer_name','from_reviewer_name','progress') if key in detail}
        if 'changes' in detail:record['count']=len(detail['changes'])
        if 'ids' in detail:record['selected_count']=len(detail['ids'])
        if detail.get('override'):record['reason']=detail['override'].get('reason')
        name = actor_name(event.action, detail, actor)
        role_code = action_role(event.action, detail)
        items.append({'id':event.id,'action':event.action,'at':event.created_at,'actor':name,
                      'actor_role':role_code,'actor_display':actor_display(name,role_code),'detail':record})
    return {'items':items,'total':total,'page':page,'page_size':size}

@app.get(PREFIX+'/versions/{version_id}/review-ledger')
def review_records(version_id:str,handoff:str='',q:str='',status:str='',page:int=1,ctx=Depends(context,scope="function")):
    db,user=ctx
    begin_report_snapshot(db)
    batch,version=svc.version_access(db,user,version_id,lock=False)
    return review_ledger.list_page(db,batch,version,handoff,q,status,page)

@app.get(PREFIX+'/versions/{version_id}/material-trail')
def material_activity(version_id:str,material_code:str='',handoff:str='',q:str='',page:int=1,event_id:str='',ctx=Depends(context,scope="function")):
    from . import material_trail
    db,user=ctx
    begin_report_snapshot(db)
    batch,version=svc.version_access(db,user,version_id,lock=False)
    return material_trail.page(db,batch,version,material_code=material_code,handoff=handoff,page=page,q=q,event_id=event_id)

@app.get(PREFIX+'/versions/{version_id}/material-trail.xlsx')
def material_activity_workbook(version_id:str,material_code:str='',handoff:str='',lang:str='zh-CN',ctx=Depends(context,scope="function")):
    from urllib.parse import quote
    from . import material_trail
    db,user=ctx
    begin_report_snapshot(db)
    batch,version=svc.version_access(db,user,version_id,lock=False)
    content=material_trail.workbook(db,batch,version,material_code=material_code,handoff=handoff,lang=lang)
    scope_label=('Handoff' if lang=='en' else '交接时点') if handoff else ('History' if lang=='en' else '操作记录')
    code_suffix='-'+material_code[:64] if material_code else ''
    name=f'{batch.number}-V{version.seq}-{scope_label}{code_suffix}.xlsx'
    return Response(content,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(name,safe=''),'Cache-Control':'private, no-store'})

@app.get(PREFIX+'/versions/{version_id}/review-head')
def review_head(version_id:str,ctx=Depends(context,scope="function")):
    db,user=ctx
    # An already open review tab can detect a handoff without reloading thousands of rows.
    row=db.execute(select(Version.revision,Batch.current_id).join(Batch,Batch.id==Version.batch_id)
                   .where(Version.id==version_id,svc.visible_batch_filter(db,user))).first()
    svc.demand(row is not None,'没有该计划的访问权限',403)
    return {'revision':row.revision,'current_id':row.current_id}

@app.get(PREFIX+'/versions/{version_id}/review-ledger.xlsx')
def review_records_workbook(version_id:str,handoff:str='',lang:str='zh-CN',ctx=Depends(context,scope="function")):
    from urllib.parse import quote
    db,user=ctx
    begin_report_snapshot(db)
    batch,version=svc.version_access(db,user,version_id,lock=False)
    content=review_ledger.workbook(db,batch,version,handoff,lang)
    name=f'{batch.number}-V{version.seq}-'+('Handoff' if handoff else 'Review')+'-detail.xlsx'
    return Response(content,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(name),'Cache-Control':'private, no-store'})

TABLE_WINDOW = 64


def table_page(user,ver,package,q,filter,page,page_size,column_filters,sort_key,sort_direction,
               table_view,include_column_options,window_size):
    facets={key:set() for key,_,kind in COLUMNS if kind=='enum'} if include_column_options else {}
    rows=query_items(ver.items,q,filter,column_filters,sort_key,sort_direction,reviewing=has_role(user,'REVIEWER') and ver.state in ('SUBMITTED','IN_REVIEW'),version_state=ver.state,facets=facets)
    groups={}
    if ver.state in ('SUBMITTED','IN_REVIEW'):
        candidates=ver.items
        if q or column_filters not in ({},'{}',''):
            candidates=rows if filter=='all' else query_items(ver.items,q,'all',column_filters,version_state=ver.state)
        groups=review_group_progress(candidates)
    page_size=max(1,min(page_size,MAX_ROWS));page=max(page,1)
    page_rows=rows[(page-1)*page_size:page*page_size]
    window=min(max(window_size,0),TABLE_WINDOW)
    result={'page':page,'page_size':page_size,'total':len(rows),'summary':svc.version_counts(ver),'review_groups':groups,
            'column_options':{key:sorted(values) for key,values in facets.items()}}
    if window and len(page_rows)>window:
        result['page_ids']=[row['id'] for row in page_rows]
        positions={row['id']:i for i,row in enumerate(ver.items)}
        result['page_positions']=[positions[id_] for id_ in result['page_ids']]
        page_rows=page_rows[:window]
    result['items']=[table_item(row,ver.state,table_view,package) for row in page_rows]
    return result


@app.get(PREFIX+'/versions/{version_id}')
def get_version(version_id:str,q:str='',filter:str='all',page:int=1,page_size:int=30,column_filters:str='{}',sort_key:str='',sort_direction:str='asc',include_batch_context:bool=False,table_view:bool=False,include_column_options:bool=True,ctx=Depends(context,scope="function"),window_size:int=0):
    db,user=ctx;batch,ver=svc.version_access(db,user,version_id,lock=False,reuse_rows=True)
    rule=db.get(Rule,ver.rule_id)
    snap=db.get(Snapshot,ver.snapshot_id,options=[defer(Snapshot.items)]) if ver.snapshot_id else None
    latest_rule=svc.active_rule(db,batch.warehouse)
    return {'id':ver.id,'seq':ver.seq,'revision':ver.revision,'state':ver.state,'batch_id':batch.id,'owner':batch.owner,
            **svc.assignment(db,batch,ver),
            'last_handoff':next(iter(review_ledger.transfers(db,batch,ver,latest=True)),None) if ver.state!='DRAFT' or ver.reviewer_id else None,
            **svc.plan_undo.hints(db,user,batch,ver),
            **({'batch_current_id':batch.current_id,'batch_state':batch.state,'batch_updated_at':batch.updated_at} if include_batch_context else {}),
            **table_page(user,ver,rule.package,q,filter,page,page_size,column_filters,sort_key,sort_direction,table_view,include_column_options,window_size),
            'columns':review_columns(db,batch,ver,rule,snap,FILES,COLUMNS),
            'snapshot':{'id':snap.id,'name':snap.name,'as_of':snap.as_of,'basis':snap.basis,'net_mode':snap.net_mode} if snap else None,
            'rule':{'id':rule.id,'name':rule.name,'published_at':rule.published_at,'params':rule.package['params'],'model':rule.package.get('model','0804'),'v3_revision':rule.package.get('v3_revision'),'v4_revision':rule.package.get('v4_revision'),'has_material_basis':bool(rule.package.get('master_data') or rule.package.get('target_policy'))},
            'latest_rule_id':latest_rule.id,'latest_rule_name':latest_rule.name}

def filter_items(items,q='',filter='all'):
    return query_items(items,q,filter)

@plan_reads.post(PREFIX+'/versions/{version_id}/table')
def plan_table(version_id:str,column_filters:dict,q:str='',filter:str='all',page:int=1,page_size:int=30,sort_key:str='',sort_direction:str='asc',window_size:int=0,ctx=Depends(context,scope="function")):
    # Checklist selections can contain thousands of material numbers. Keep them out of URLs.
    return get_version(version_id,q,filter,page,page_size,column_filters,sort_key,sort_direction,
                       include_batch_context=True,table_view=True,include_column_options=False,ctx=ctx,window_size=window_size)


class RowWindow(BaseModel):
    revision:int
    ids:list[str]=Field(min_length=1,max_length=TABLE_WINDOW)
    positions:list[int]|None=Field(default=None,max_length=TABLE_WINDOW)


@plan_reads.post(PREFIX+'/versions/{version_id}/table-rows')
def table_rows(version_id:str,window:RowWindow,ctx=Depends(context,scope="function")):
    db,user=ctx
    begin_report_snapshot(db)
    version=db.get(Version,version_id,options=[defer(Version.items)])
    svc.demand(version is not None,'版本不存在',404)
    batch=svc.batch_access(db,user,version.batch_id)
    svc.demand(window.revision==version.revision,'计划已更新，请刷新',409)
    counts=version.row_counts or {}
    legacy=batch.state=='RETURNED' and version.state=='DRAFT' and (
        not counts or counts.get('rejected') or counts.get('return_marked'))
    if window.positions is not None and not legacy and db.get_bind().dialect.name in ('mysql','sqlite'):
        svc.demand(len(window.positions)==len(window.ids) and all(0<=p<MAX_ROWS for p in window.positions),'行位置无效')
        snapshot=cached_rows(db,version)
        if snapshot is not None:
            svc.demand(all(pos<len(snapshot) for pos in window.positions),'行位置与本版本不符')
            rows=[snapshot[pos] for pos in window.positions]
        else:
            # A cold worker extracts the small window without decoding the whole version.
            paths=[f'$[{pos}]' for pos in window.positions]
            record=db.execute(select(func.json_extract(Version.items,*paths)).where(
                Version.id==version.id,Version.revision==window.revision)).first()
            svc.demand(record is not None,'计划已更新，请刷新',409)
            value=record[0]
            if isinstance(value,(str,bytes,bytearray)):
                value=json.loads(value)
            rows=[value] if len(paths)==1 else value
        svc.demand(isinstance(rows,list) and [r.get('id') if isinstance(r,dict) else None for r in rows]==window.ids,'行位置与本版本不符')
    else:
        svc.reopen_legacy_rejections(batch,version)
        wanted=set(window.ids)
        indexed={row['id']:row for row in version.items if row['id'] in wanted}
        svc.demand(len(indexed)==len(wanted),'所选记录不属于当前版本')
        rows=[indexed[id_] for id_ in window.ids]
    package=db.get(Rule,version.rule_id).package
    return {'revision':version.revision,'items':[table_item(row,version.state,True,package) for row in rows]}

@app.post(PREFIX+'/versions/{version_id}/column-options/{column}')
def plan_column_options(version_id:str,column:str,column_filters:dict,q:str='',filter:str='all',ctx=Depends(context,scope="function")):
    db,user=ctx
    _,version=svc.version_access(db,user,version_id,lock=False,reuse_rows=True)
    return {'options':column_choices(version.items,column,q,filter,column_filters,version.state)}

@app.get(PREFIX+'/versions/{version_id}/material-basis')
def material_basis(version_id:str,code:str,ctx=Depends(context,scope="function")):
    db,user=ctx
    _,version=svc.version_access(db,user,version_id,lock=False)
    svc.demand(0<len(code.strip())<=120,'请输入有效物料号')
    _,basis=apply_governance({'material_code':code.strip()},db.get(Rule,version.rule_id).package)
    return {'code':code.strip(),'basis':basis}

@app.get(PREFIX+'/versions/{version_id}/items/{row_id}')
def get_version_item(version_id:str,row_id:str,ctx=Depends(context,scope="function")):
    db,user=ctx
    _,version=svc.version_access(db,user,version_id,lock=False,reuse_rows=True)
    row=next((item for item in version.items if item['id']==row_id),None)
    svc.demand(row is not None,'本版本没有这条计划行',404)
    return table_item(row,version.state,package=db.get(Rule,version.rule_id).package)

@app.post(PREFIX+'/versions/{version_id}/items/{row_id}/adjusted-advice')
def adjusted_preview(version_id:str,row_id:str,data:dict,ctx=Depends(context,scope="function")):
    db,user=ctx
    _,ver=svc.version_access(db,user,version_id,lock=False,reuse_rows=True)
    rule=db.get(Rule,ver.rule_id)
    row=next((r for r in ver.items if r['id']==row_id),None)
    svc.demand(row is not None,'本版本没有这条计划行',404)
    amount,advice=svc.trial_quantity(row,rule,data.get('adjusted_plan'))
    return {'adjusted_plan':amount,'advice':advice}

@app.get(PREFIX+'/versions/{version_id}/selection')
def select_rows(version_id:str,q:str='',filter:str='all',column_filters:str='{}',sort_key:str='',sort_direction:str='asc',ctx=Depends(context,scope="function")):
    db,user=ctx;batch,ver=svc.version_access(db,user,version_id,lock=False,reuse_rows=True)
    return {'ids':[r['id'] for r in query_items(ver.items,q,filter,column_filters,sort_key,sort_direction,reviewing=has_role(user,'REVIEWER') and ver.state in ('SUBMITTED','IN_REVIEW'),version_state=ver.state)]}

@app.post(PREFIX+'/versions/{version_id}/selection')
def plan_table_selection(version_id:str,column_filters:dict,q:str='',filter:str='all',sort_key:str='',sort_direction:str='asc',ctx=Depends(context,scope="function")):
    return select_rows(version_id,q,filter,column_filters,sort_key,sort_direction,ctx)

@app.post(PREFIX+'/versions/{version_id}/issue-preview')
def preview_draft_issues(version_id:str,data:dict,ctx=Depends(context,scope="function")):
    from .plan_issues import issue_preview
    db,user=ctx
    batch,version=svc.version_access(db,user,version_id,lock=False)
    svc.editable(user,batch,version,data.get('revision'))
    return issue_preview(version,db.get(Rule,version.rule_id),data.get('edits',{}),data.get('group','all'),data.get('page',1))

@app.get(PREFIX+'/versions/{version_id}/confirmation')
def get_confirmation(version_id:str,stage:str='submit',all:bool=False,ctx=Depends(context,scope="function")):
    db,user=ctx;batch,ver=svc.version_access(db,user,version_id,lock=False)
    svc.demand(stage in ('submit','finalize'),'确认阶段无效')
    if stage=='submit':svc.editable(user,batch,ver,ver.revision)
    else:
        role(user,'REVIEWER');svc.demand(user.id!=batch.owner,'不能审批自己的计划',403)
        svc.demand(ver.state in ('SUBMITTED','IN_REVIEW'),'当前版本不在复审中',409)
    rows=ver.items
    if stage=='submit':
        rule=db.get(Rule,ver.rule_id)
        svc.check_submission_inputs(rows, rule.package)
        rows=[{**r,'result':svc.plan_result(r['input'],rule,ver.snapshot_id)} for r in rows]
    report=confirmation(rows,stage,ver.revision,all_rows=all)
    if stage=='submit':
        report['submission_recipients']=svc.submission_choices(db,batch,ver)
    return report

@app.patch(PREFIX+'/versions/{version_id}/items')
def edit_rows(version_id:str,data:dict,ctx=Depends(context,scope="function")):
    return svc.patch_items(*ctx,version_id,data)

@app.post(PREFIX+'/versions/{version_id}/review-summary')
def review_summary(version_id:str,data:dict,ctx=Depends(context,scope="function")):
    db,user=ctx;role(user,'REVIEWER');batch,ver=svc.version_access(db,user,version_id,lock=False)
    ids=set(data.get('ids',[]));svc.demand(ids and ids<={r['id'] for r in ver.items},'请选择当前版本的记录')
    selected=[r for r in ver.items if r['id'] in ids]
    rows=[r for r in selected if not r.get('decision')] if data.get('only_pending') is True else selected
    exceptions=sum(approval_status(r['result'])=='EXCEPTION_APPROVED' for r in rows)
    summary={'flags':sorted({flag for r in rows for flag in r['result']['manual_flags']}),'exception':bool(exceptions),
             'exception_count':exceptions,'count':len(rows)}
    if data.get('only_pending') is True:
        summary.update(preserved=len(selected)-len(rows),
                       preserved_rejected=sum(releases.status(r) in releases.REJECTED for r in selected),
                       errors=sum(r['result']['data_status']=='ERROR' for r in rows),
                       delayed=sum(r['result'].get('delay_replenishment') is True for r in rows))
    return summary

@app.get(PREFIX+'/versions/{version_id}/reviewers')
def review_candidates(version_id:str,ctx=Depends(context,scope="function")):
    db,user=ctx
    role(user,'REVIEWER')
    batch,ver=svc.version_access(db,user,version_id,lock=False)
    svc.demand(ver.state in svc.ACTIVE_REVIEW_STATES and batch.current_id==ver.id,'当前版本不在复审中',409)
    svc.demand(svc.eligible_reviewer(user,batch),'没有本计划的复审权限',403)
    candidates=db.scalars(select(User).where(User.active.is_(True)).order_by(User.name,User.username))
    return [{'id':u.id,'name':u.name,'username':u.username} for u in candidates
            if u.id!=ver.reviewer_id and svc.eligible_reviewer(u,batch)]

@app.post(PREFIX+'/versions/{version_id}/items')
def append_rows(version_id:str,data:dict,ctx=Depends(context,scope="function")):
    return svc.add_items(*ctx,version_id,data)
@app.delete(PREFIX+'/versions/{version_id}/items')
def remove_rows(version_id:str,data:dict,ctx=Depends(context,scope="function")):
    return svc.delete_items(*ctx,version_id,data)
@app.post(PREFIX+'/versions/{version_id}/basis')
def change_basis(version_id:str,data:dict,ctx=Depends(context,scope="function")):
    return svc.switch_basis(*ctx,version_id,data)

@app.post(PREFIX+'/versions/{version_id}/snapshot-preview')
def preview_snapshot(version_id:str,data:dict,ctx=Depends(context,scope="function")):
    return svc.preview_basis(*ctx,version_id,data)

def action_route(action):
    def endpoint(version_id:str,data:dict,request:Request,ctx=Depends(context,scope="function")):
        db,user=ctx
        def perform():
            result = action(db,user,version_id,data)
            if action in (svc.submit,svc.claim,svc.transfer,svc.finalize,svc.return_batch):
                svc.plan_undo.forget(db,version_id)
            return result
        return once(db,user,request,data,perform,replay_conflicts=action in (svc.plan_undo.undo,svc.plan_undo.redo),
                    on_replay=lambda:svc.version_access(db,user,version_id,lock=False))
    return endpoint
class ReviewTableView(BaseModel):
    q:str=''
    filter:str='all'
    page:int=Field(default=1,ge=1)
    page_size:int=Field(default=15,ge=1,le=MAX_ROWS)
    column_filters:dict=Field(default_factory=dict)
    sort_key:str=''
    sort_direction:str='asc'


@app.post(PREFIX+'/versions/{version_id}/reviews')
def save_reviews(version_id:str,data:dict,request:Request,ctx=Depends(context,scope="function")):
    db,user=ctx
    try:
        view=ReviewTableView.model_validate(data['table_view']) if 'table_view' in data else None
    except ValidationError:
        raise HTTPException(422,'表格范围无效')
    current=None
    def perform():
        nonlocal current
        current=svc.review_access(db,user,version_id,data.get('revision'),decision_edit=True)
        return svc.review(db,user,version_id,data,access=current)
    def replay():
        nonlocal current
        current=svc.version_access(db,user,version_id,lock=False)
    receipt=once(db,user,request,data,perform,on_replay=replay)
    if view is None:
        return receipt
    batch,version=current
    # Keep the durable idempotency receipt small. A replay reads the latest authorized projection.
    page=table_page(user,version,db.get(Rule,version.rule_id).package,**view.model_dump(),
                    table_view=True,include_column_options=False,window_size=TABLE_WINDOW)
    return {**receipt,'table':{**page,'id':version.id,'revision':version.revision,'state':version.state,
            'batch_current_id':batch.current_id,'batch_state':batch.state,'batch_updated_at':batch.updated_at,
            **svc.assignment(db,batch,version),**svc.plan_undo.hints(db,user,batch,version)}}


for name,fn in [('undo',svc.plan_undo.undo),('redo',svc.plan_undo.redo),('submit',svc.submit),('claim',svc.claim),('transfer',svc.transfer),('finalize',svc.finalize),('return',svc.return_batch)]:
    app.add_api_route(PREFIX+'/versions/{version_id}/'+name,action_route(fn),methods=['POST'])

@app.post(PREFIX+'/batches/{batch_id}/copy')
def copy_batch(batch_id:str,data:dict,request:Request,ctx=Depends(context,scope="function")):
    db,user=ctx;old=svc.batch_access(db,user,batch_id)
    def do_copy():
        role(user,'PLANNER')
        _,v=svc.version_access(db,user,data.get('version_id',old.current_id))
        svc.demand(v.batch_id==old.id,'请选择本计划的来源版本')
        if 'revision' in data:svc.demand(data['revision']==v.revision,'来源计划已更新，请重新打开后复制',409)
        new=svc.new_batch(db,user,{'warehouse':old.warehouse,'snapshot_id':v.snapshot_id,'title':data.get('title',old.title[:115]+' · 副本'),'period':data.get('period',old.period)},
                          copied_from={'source_number':old.number,'source_seq':v.seq,'source_version_id':v.id},source_rows=v.items)
        nv=db.get(Version,new.current_id)
        if 'rule_id' in data:svc.demand(nv.rule_id==data['rule_id'],'生效标准已更新，请刷新计划后重试',409)
        return svc.batch_json(db,new)
    return once(db,user,request,data,do_copy)

@app.post(PREFIX+'/batches/{batch_id}/void')
def void_batch(batch_id:str,data:dict,request:Request,ctx=Depends(context,scope="function")):
    db,user=ctx;batch=svc.batch_access(db,user,batch_id);ver=db.get(Version,batch.current_id)
    def do_void():
        svc.editable(user,batch,ver,data.get('revision'))
        reason=str(data.get('reason') or '').strip()
        svc.demand(len(reason)<=2000,'作废备注最多2000字')
        svc.plan_undo.forget(db,ver.id)
        batch.state='VOID';ver.state='VOID';batch.updated_at=now();audit(db,user,'作废计划',batch.warehouse,batch.id,ver.id,reason=reason,material_rows=ver.items)
        return {'state':'VOID'}
    return once(db,user,request,data,do_void)

@app.get(PREFIX+'/notifications')
def notifications(all:bool=False,ctx=Depends(context,scope="function")):
    from .notification_inbox import accessible, display_notice
    db,user=ctx
    query=select(Notification,Batch.state).join(Batch,Batch.id==Notification.batch_id).where(*accessible(db,user)).order_by(Notification.created_at.desc(),Notification.id.desc())
    return [{'id':n.id,'batch_id':n.batch_id,'text':display_notice(n.text,n.kind,state),'seen':n.seen,'at':n.created_at} for n,state in db.execute(query if all else query.limit(100))]

@app.get(PREFIX+'/notification-inbox')
def notification_inbox(tab:str='all',warehouse:str='',kind:str='',page:int=1,size:int=20,ctx=Depends(context,scope="function")):
    from .notification_inbox import inbox
    svc.demand(1<=size<=100,'通知页大小无效')
    return inbox(*ctx,tab,warehouse,kind,page,size)

@app.post(PREFIX+'/notification-inbox/seen')
def mark_filtered_notifications(data:dict,ctx=Depends(context,scope="function")):
    from .notification_inbox import mark_filtered
    return mark_filtered(*ctx,data.get('tab','all'),data.get('warehouse',''),data.get('kind',''),data.get('before'))

@app.post(PREFIX+'/notifications/{note_id}/seen')
def mark_seen(note_id:str,ctx=Depends(context,scope="function")):
    from .notification_inbox import mark
    return mark(*ctx,note_id)

@app.get(PREFIX+'/versions/{version_id}/diff')
def diff_versions(version_id:str,against:str,ctx=Depends(context,scope="function")):
    db,user=ctx;batch,v=svc.version_access(db,user,version_id,lock=False);other,old=svc.version_access(db,user,against,lock=False)
    svc.demand(batch.id==other.id,'只能比较同一批次的版本')
    from .comparison import compare_items
    changes=compare_items(old.items,v.items)
    return {**changes,'rule_changed':v.rule_id!=old.rule_id,'snapshot_changed':v.snapshot_id!=old.snapshot_id,
            'from_version':{'id':old.id,'seq':old.seq},'to_version':{'id':v.id,'seq':v.seq}}

from .routes_data import router as data_router
from .routes_rules import router as rules_router
from .catalog_api import router as catalog_router
from .catalog_publication import router as catalog_publication_router
from .usage import router as usage_router
from .work_records import router as work_records_router
from .mail_delivery import router as mail_router
app.include_router(data_router,prefix=PREFIX);app.include_router(rules_router,prefix=PREFIX)
app.include_router(usage_router,prefix=PREFIX)
app.include_router(work_records_router,prefix=PREFIX)
app.include_router(mail_router,prefix=PREFIX)
app.include_router(catalog_router,prefix=PREFIX)
app.include_router(catalog_publication_router,prefix=PREFIX)
app.include_router(plan_reads)

@app.get('/')
@app.get(BASE_PATH)
def root(request:Request):
    query=request.scope.get('query_string',b'').decode('latin-1')
    return RedirectResponse(BASE_PATH+'/'+('?' + query if query else ''),status_code=307)
# Windows may register .svg as image/svg, which browsers reject with nosniff.
mimetypes.add_type('image/svg+xml', '.svg')
mimetypes.add_type('font/woff2', '.woff2')
dist=UI_DIR
if (dist/'assets').exists():app.mount(BASE_PATH+'/assets',BuildAssets(directory=dist/'assets'),name='assets')
@app.get(BASE_PATH+'/favicon.svg')
def favicon():return FileResponse(dist/'favicon.svg',media_type='image/svg+xml')
@app.get(BASE_PATH+'/{path:path}')
def frontend(path:str):
    if path.startswith('api/'):raise HTTPException(404,'接口不存在')
    if not (dist/'index.html').exists():raise HTTPException(503,'前端尚未构建，请运行初始化脚本')
    return FileResponse(dist/'index.html',headers={'Cache-Control':'no-cache'})
