import json
import shutil
from typing import Annotated, Literal

from sqlalchemy.exc import OperationalError
from fastapi import Body, APIRouter, HTTPException, Query, Request
from sqlalchemy import delete, func, select, text

from .api import DB, Key
from .ai.providers import registry, settings
from .media import serve_blob
from .models import Media, MediaBlob, Output, Work
from .permissions import Selection, targets
from .pipeline import PIPELINES
from .worker import ACTIVE, accessible

router = APIRouter(prefix="/api", tags=["后台处理"])
TRANSITIONS = {
    "pause": (("queued", "running"), "paused", "已暂停"),
    "resume": (("paused",), "queued", "等待重新处理"),
    "cancel": (ACTIVE, "cancelled", "已取消"),
    "retry": (("failed",), "queued", "等待重试"),
}


@router.get("/pipelines")
def pipelines(db: DB):
    return [{"kind": k,"enabled": p.run is not None or (k in registry.items and settings(db,k).enabled and registry.items[k].ready()),"inputs": p.required,"accepts":p.accepts}
            for k,p in PIPELINES.items()]


@router.post("/jobs/prepare", status_code=202)
def prepare(data: Selection, db: DB, paused: bool = False):
    _, rows = targets(db, "media", data.ids)
    if not all(accessible(db, m) for m in rows):
        raise HTTPException(403, "所选媒体包含过期授权")
    active = set(db.scalars(select(Work.media_id).where(Work.state.in_(ACTIVE), Work.media_id.in_(data.ids))))
    jobs = [Work(media_id=m.id, kind="prepare", state="paused" if paused else "queued")
            for m in rows if m.id not in active]
    db.add_all(jobs)
    db.flush()
    result = {"ids":[j.id for j in jobs], "skipped":len(active)}
    db.commit()
    return result


@router.post("/jobs/audit", status_code=202)
def audit(db: DB):
    db.execute(text("BEGIN IMMEDIATE"))
    if db.scalar(select(Work.id).where(Work.kind=="audit", Work.state.in_(ACTIVE))):
        raise HTTPException(409, "已有完整性检查任务")
    job = Work(kind="audit", state="queued")
    db.add(job)
    db.flush()
    key = job.id
    db.commit()
    return {"id": key}


@router.get("/jobs")
def jobs(db: DB, page: Annotated[int, Query(ge=1, le=10000000)] = 1,
         state: Literal["queued","running","paused","failed","done","cancelled"] | None = None):
    query = select(Work, Media.filename).outerjoin(Media)
    counts = dict(db.execute(select(Work.state,func.count()).group_by(Work.state)).all())
    if state:
        query = query.where(Work.state==state)
    rows = db.execute(query.order_by(Work.id.desc()).offset((page-1)*20).limit(20))
    return {"counts":counts,"total":counts.get(state,0) if state else sum(counts.values()),
            "items":[dict({c.name:getattr(j,c.name) for c in Work.__table__.columns},filename=name)
                     for j,name in rows]}


@router.post("/jobs/{key}/{action}")
def control(key: Key, action: Literal["pause","resume","retry","cancel"], db: DB):
    db.execute(text("BEGIN IMMEDIATE"))
    job = db.get(Work,key)
    if not job:
        raise HTTPException(404,"任务已删除")
    allowed, state, message = TRANSITIONS[action]
    if job.state not in allowed:
        raise HTTPException(409,"任务状态已变化，请刷新")
    if state=="queued":
        if job.media_id and not accessible(db,db.get(Media,job.media_id)):
            raise HTTPException(403,"请先恢复媒体及所属内容授权")
        if job.media_id and db.scalar(select(Work.id).where(Work.media_id==job.media_id, Work.state.in_(ACTIVE), Work.id!=key)):
            raise HTTPException(409,"已有相同任务在队列中")
        if job.kind=="audit" and db.scalar(select(Work.id).where(Work.kind=="audit", Work.state.in_(ACTIVE), Work.id!=key)):
            raise HTTPException(409,"已有相同任务在队列中")
        job.progress = 0
    job.state, job.message = state, message
    db.commit()
    return {"state":state}


@router.get("/media/{key}/outputs")
def outputs(key: Key, db: DB):
    media = db.get(Media,key)
    if not media:
        raise HTTPException(404,"媒体不存在")
    if not accessible(db,media):
        raise HTTPException(403,"授权已到期")
    result = {"metadata":None, "files":[], "expires_at":media.expires_at}
    if media.item_id:
        from .models import RawItem
        parent = db.get(RawItem,media.item_id).expires_at
        if parent and (not media.expires_at or parent < media.expires_at):
            result["expires_at"] = parent
    for row in db.scalars(select(Output).where(Output.media_id==key).order_by(Output.id)):
        if row.kind=="metadata":
            result["metadata"] = json.loads(row.data)
        else:
            result["files"].append({c.name:getattr(row,c.name) for c in Output.__table__.columns if c.name!="data"})
    return result


@router.get("/outputs/{key}/file")
def artifact(key: Key, db: DB, request: Request):
    row = db.get(Output,key)
    if not row or row.kind=="metadata":
        raise HTTPException(404,"处理结果已清理")
    media = db.get(Media,row.media_id)
    if not accessible(db,media):
        raise HTTPException(403,"授权已到期")
    return serve_blob(request,db,media,row)


@router.get("/storage")
def storage(db: DB):
    pages = db.scalar(text("PRAGMA page_count"))
    free = db.scalar(text("PRAGMA freelist_count"))
    unit = db.scalar(text("PRAGMA page_size"))
    original = db.scalar(select(func.sum(MediaBlob.size))) or 0
    logical = db.scalar(select(func.sum(MediaBlob.size)).select_from(Media).join(MediaBlob)) or 0
    derived = db.scalar(select(func.sum(Output.size))) or 0
    return {"original":original, "saved":logical-original, "derived":derived,
            "database":unit*pages, "reusable":unit*free,
            "available":shutil.disk_usage(db.get_bind().url.database).free}


@router.post("/storage/clear")
def clear(data: Selection, db: DB):
    targets(db, "media", data.ids)
    if db.scalar(select(Work.id).where(Work.media_id.in_(data.ids),Work.state.in_(ACTIVE))):
        raise HTTPException(409,"请先结束所选媒体的后台任务")
    db.execute(delete(Work).where(Work.media_id.in_(data.ids),Work.kind.in_(list(registry.items))))
    count = db.execute(delete(Output).where(Output.media_id.in_(data.ids))).rowcount
    db.commit()
    return {"deleted":count}



@router.post("/storage/compact")
def compact(db: DB, confirmed: Annotated[Literal[True], Body(embed=True)]):
    if db.scalar(select(Work.id).where(Work.state.in_(("running","queued")))):
        raise HTTPException(409,"请在队列空闲后整理")
    engine = db.get_bind()
    db.close()
    usage = shutil.disk_usage(engine.url.database)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        size = conn.scalar(text("PRAGMA page_count")) * conn.scalar(text("PRAGMA page_size"))
        if usage.free < size*2:
            raise HTTPException(409,"可用空间不足，请至少保留数据库大小两倍的空闲空间")
        try:
            conn.exec_driver_sql("VACUUM")
        except OperationalError:
            raise HTTPException(409,"数据库正忙或空间不足，无法整理") from None
    return {"compacted":True}



@router.get("/media/{key}/pipelines")
def plan(key: Key, db: DB):
    from .stages import plan_inputs
    media = db.get(Media, key)
    if not media:
        raise HTTPException(404, "媒体不存在")
    if not accessible(db, media):
        raise HTTPException(403, "授权已到期")
    outputs = db.scalars(select(Output).where(Output.media_id==key).order_by(Output.ordinal)).all()
    return {"media_id":key, "account_id":media.account_id, "item_id":media.item_id,
            "plans":plan_inputs(db.get(MediaBlob,media.blob_id), outputs)}



