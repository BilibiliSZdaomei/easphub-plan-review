"""Reassign open work while retaining immutable submitter and order events."""
from sqlalchemy import select
from sqlalchemy.orm import defer
from . import orders, plan_visibility
from .auth import role
from .db import Batch, User, Version, audit, now, begin_report_snapshot
from .exceptions import demand
from .roles import has_role
from .rules import fingerprint

OPEN = ("DRAFT","RETURNED","SUBMITTED","IN_REVIEW")


def pending(db, admin, source_id=None):
    role(admin, "ADMIN")
    query = (select(Batch, Version.revision, Version.reviewer_id, User.active, User.warehouses)
             .join(Version, Version.id==Batch.current_id).join(User, User.id==Batch.owner)
             .where(Batch.state.notin_(("VOID",plan_visibility.TRASHED)), Batch.warehouse.in_(admin.warehouses)))
    if source_id:
        query = query.where(Batch.owner==source_id)
    rows = db.execute(query.order_by(Batch.updated_at.desc())).all()
    releases = orders.headers(db, [b.id for b,*_ in rows])
    result = []
    for b, revision, reviewer, active, warehouses in rows:
        if not set(warehouses) <= set(admin.warehouses):
            continue
        rounds = releases.get(b.id, [])
        remaining = sum(r["pending"]+r["partial"]+r["unknown"]+r["invalid"] for r in rounds)
        if b.state not in OPEN and not remaining:
            continue
        token = fingerprint([b.owner, b.current_id, b.updated_at, revision, orders.stamp(rounds)])
        result.append(dict(id=b.id, number=b.number, title=b.title, warehouse=b.warehouse,
                           state=b.state, owner=b.owner, active=active, outstanding=remaining,
                           reviewer=reviewer, token=token))
    return result


def transfer(db, admin, source, data):
    role(admin, "ADMIN")
    begin_report_snapshot(db, will_write=True)
    ids = data.get("plans")
    reason = str(data.get("reason") or "").strip()
    target = data.get("target")
    demand(isinstance(ids,dict) and 0 < len(ids) <= 200, "每次请选择 1 至 200 份计划")
    demand(isinstance(target,str) and source!=target and 0 < len(reason)<=200, "请选择接手人并填写交接原因")
    versions = db.scalars(select(Version).join(Batch,Batch.current_id==Version.id)
                          .where(Batch.id.in_(ids), Batch.owner==source, Batch.warehouse.in_(admin.warehouses))
                          .options(defer(Version.items)).order_by(Version.id).with_for_update()).all()
    locked = db.scalars(select(Batch).where(Batch.id.in_(ids), Batch.owner==source,
                         Batch.warehouse.in_(admin.warehouses)).order_by(Batch.id).with_for_update()).all()
    users = {u.id:u for u in db.scalars(select(User).where(User.id.in_([source,target]))
                                       .order_by(User.id).with_for_update())}
    demand(source in users and target in users and users[target].active and has_role(users[target],"PLANNER")
           and all(set(u.warehouses)<=set(admin.warehouses) for u in users.values()), "人员不在管理范围或接手人不可用",403)
    demand(len(locked)==len(versions)==len(ids) and {v.id for v in versions}=={b.current_id for b in locked},
           "计划归属或版本已变化，请刷新",409)
    current = {row["id"]:row["token"] for row in pending(db,admin,source)}
    demand(all(current.get(i) and current[i]==t for i,t in ids.items()), "计划或下单进度已变化，请刷新",409)
    demand(all(b.warehouse in users[target].warehouses for b in locked), "接手人缺少对应仓库权限",403)
    involved = db.scalar(select(Batch.id).where(Batch.id.in_(ids),
                         plan_visibility.review_involvement(db,target)).limit(1))
    demand(not involved, "接手人参与过所选计划的复审，请更换接手人",409)
    for batch in locked:
        batch.owner = target
        batch.updated_at = now()
        audit(db,admin,"移交计划",batch.warehouse,batch.id,batch.current_id,
              from_id=source, from_name=users[source].name, to_id=target, to_name=users[target].name,
              reason=reason)
    db.flush()
    return {"count":len(locked)}
