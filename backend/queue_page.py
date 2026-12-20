"""Scope and count in SQL before reading the current page of summaries."""
import calendar
import unicodedata
from sqlalchemy import and_, case, func, or_, select, true, false

from . import plan_visibility
from .db import Audit, Batch, Version, User, Warehouse
from .models import OrderRound
from .periods import period_info
from .roles import has_role

SIZE = 12
COMPLETED = ("APPROVED","PARTIALLY_APPROVED","REJECTED")
ARCHIVE = (*COMPLETED,"VOID")
STATES = {"APPROVED":"整单通过 Approved Approve plan","REJECTED":"整单不批准 Rejected Reject plan",
          "IN_REVIEW":"复审中 In review", "SUBMITTED":"待复审 Submitted Pending review",
          "RETURNED":"已退回 Returned","DRAFT":"草稿 Draft","VOID":"已作废 Void",
          "PARTIALLY_APPROVED":"历史结案（旧规则） Legacy"}
DASHES = str.maketrans("‐‑–—", "----")


def fold(text):
    return unicodedata.normalize("NFKC", text).lower().translate(DASHES)


def matching_ids(db, query, term, names, aliases, periods):
    # Unicode NFKC, combined multi-column terms and translated warehouse names.
    words = fold(term).split()
    if not words:
        return true()
    rows = db.execute(query.with_only_columns(Batch.id, Batch.title, Batch.number, Batch.warehouse,
                      Batch.owner, Batch.period, Batch.state, Version.reviewer_name))
    found = []
    for bid,title,number,warehouse,owner,period,state,reviewer in rows:
        info = periods[period]
        extra = ""
        if info["kind"]=="month":
            extra = calendar.month_name[int(period[-2:])] + " " + period[:4]
        elif info["kind"]=="week":
            extra = period[:4]+" · Week "+str(int(period[-2:]))
        line = fold(" ".join((title,number,warehouse,aliases.get(warehouse,""),names[owner],
                              reviewer or "", period,info["label"],extra,STATES.get(state,state))))
        if all(word in line for word in words):
            found.append(bid)
    return Batch.id.in_(found)


def select_page(db,user,view,page,category,state,owner,warehouse,period,start,end,search,aliases):
    visible = plan_visibility.visible_batch_filter(db,user)
    history = view=="history"
    base = and_(visible,Batch.state.in_(ARCHIVE)) if history else visible
    names = dict(db.execute(select(User.id,User.name).join(Batch,Batch.owner==User.id)
                            .where(base).distinct()).all())
    scope = and_(base, Batch.warehouse==warehouse) if warehouse else base
    periods = {p:period_info(p,strict=False) for p in db.scalars(select(Batch.period).where(scope).distinct())}
    options = dict(people=list(names.items()), periods=[[k,v["label"],v["start"] or k] for k,v in periods.items()])
    query = select(Batch.id).join(Version, and_(Version.id==Batch.current_id, Version.batch_id==Batch.id)).where(scope)
    for value,condition in ((owner,Batch.owner==owner),(period,Batch.period==period),
                            (start,Batch.updated_at>=start),(end,Batch.updated_at<end)):
        if value:
            query = query.where(condition)
    if search.strip():
        labels = {code:name+" "+aliases.get(code,"") for code,name in
                  db.execute(select(Warehouse.code,Warehouse.name).where(Warehouse.code.in_(user.warehouses)))}
        query = query.where(matching_ids(db,query,search,names,labels,periods))

    own = Batch.owner==user.id
    reviewing = Batch.state.in_(("SUBMITTED","IN_REVIEW"))
    can_review = false()
    if has_role(user,"REVIEWER"):
        eligible = {wh:[] for wh in user.warehouses}
        for u in db.scalars(select(User).where(User.active.is_(True))):
            if has_role(u,"REVIEWER"):
                for wh in u.warehouses:
                    if wh in eligible:
                        eligible[wh].append(u.id)
        assigned = or_(false(), *(and_(Batch.warehouse==wh, Version.reviewer_id.in_(ids))
                                 for wh,ids in eligible.items()))
        previous = select(1).select_from(Audit).where(Audit.batch_id==Batch.id, Audit.action=="移交计划",
                    Audit.detail["from_id"].as_string()==user.id).correlate(Batch).exists()
        can_review = and_(reviewing,~own,~previous,or_(Version.reviewer_id.is_(None),
                          Version.reviewer_id==user.id,~assigned))
    can_edit = and_(own,Batch.state.in_(("DRAFT","RETURNED")))
    pending = or_(can_review,can_edit)
    waiting = and_(reviewing,~can_review)
    done = Batch.state.in_(COMPLETED)
    legacy = Batch.state=="PARTIALLY_APPROVED"
    has_legacy = db.execute(query.where(legacy).limit(1)).first() is not None
    if state=="awaitingFinal":
        total = Version.row_counts["total"].as_integer()
        query = query.where(Batch.state=="IN_REVIEW",total>0,Version.row_counts["reviewed"].as_integer()==total)
    elif state!="all":
        query = query.where({"pending":pending,"active":~Batch.state.in_(ARCHIVE),
                             "completed":done}.get(state,Batch.state==state))
    groups = {"pending":pending, "waiting":waiting, "completed":done}
    counts = db.execute(query.with_only_columns(func.count(Batch.id).label("all"),
        *(func.count(case((value,1))).label(k) for k,value in groups.items()),maintain_column_froms=True)).mappings().one()
    group = category if view=="home" and category in groups else "all"
    if group!="all":
        query=query.where(groups[group])
    size=counts[group]
    pages=max(1,(size+SIZE-1)//SIZE)
    page=min(page,pages)
    priority = case((can_review,0),(and_(can_edit,Batch.state=="RETURNED"),1),(can_edit,2),
                    (and_(waiting,own),3),(Batch.state=="VOID",6),(done,5),else_=4)
    if not history:
        query=query.order_by(priority,case((can_review,Batch.updated_at)).asc())
    ids = list(db.scalars(query.order_by(Batch.updated_at.desc(),Batch.id).offset((page-1)*SIZE).limit(SIZE)))
    due = (select(func.sum(func.coalesce(OrderRound.counts["pending"].as_integer(),0)+
                           func.coalesce(OrderRound.counts["partial"].as_integer(),0)))
           .select_from(OrderRound).join(Version,Version.id==OrderRound.version_id)
           .join(Batch,Batch.id==Version.batch_id).where(visible,OrderRound.verified.is_(True),
             or_(Version.state=="RELEASED_WITH_RETURNS",and_(Version.id==Batch.current_id,Version.state=="APPROVED"))))
    return ids, dict(**options,counts=dict(counts),total=size,has_legacy=has_legacy,due=int(db.scalar(due) or 0),
                     pages=pages,page=page,start=(page-1)*SIZE)
