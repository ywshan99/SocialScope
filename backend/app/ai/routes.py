import json
from typing import Literal, Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from sqlalchemy import select, func, text

from ..api import DB, Key
from ..models import Account, Analysis, Citation, EvidenceRow, Media, MediaBlob, ModelSetting, Work, RawItem, Output
from ..permissions import Selection, targets
from ..worker import ACTIVE, accessible
from .contracts import Settings, Strict
from .execution import inputs
from .providers import registry, settings

router = APIRouter(prefix="/api/ai",tags=["本地模型与证据"])
Kind = Literal["ocr","transcription"]


@router.get("/providers")
def providers(db:DB):
    return [dict(kind=k,name=s.name,version=s.revision,devices=s.devices,ready=s.ready(),config=settings(db,k))
            for k,s in registry.items.items()]


@router.put("/providers/{kind}")
def configure(kind:Kind, config:Settings, db:DB):
    if config.device!="auto" and config.device not in registry.items[kind].devices:
        raise HTTPException(422,"该模型不支持所选设备")
    db.merge(ModelSetting(kind=kind,config=config.model_dump_json()))
    db.commit()
    return config


@router.post("/jobs/{kind}",status_code=202)
def submit(kind:Kind,data:Selection,db:DB):
    _,rows=targets(db,"media",data.ids)
    spec=registry.items[kind]
    config=settings(db,kind)
    if not config.enabled or not spec.ready():
        raise HTTPException(409,"模型未启用或缺少本地权重")
    ids=[]
    for m in rows:
        if not accessible(db,m):
            raise HTTPException(403,"授权已到期")
        blob=db.get(MediaBlob,m.blob_id)
        if (kind=="ocr" and blob.mime.startswith("audio/")) or (kind=="transcription" and blob.mime.startswith("image/")):
            raise HTTPException(422,"所选媒体类型不适用于该模型")
        if db.scalar(select(Work.id).where(Work.media_id==m.id,Work.state.in_(ACTIVE))):
            raise HTTPException(409,"请先完成或取消已有媒体任务")
        if not inputs(db,m,kind):
            raise HTTPException(409,"请先提交预处理并确认存在关键帧或音轨")
        job=Work(kind=kind,media_id=m.id,state="queued")
        db.add(job)
        db.flush()
        db.add(Analysis(job_id=job.id,account_id=m.account_id,subject_id=db.get(Account,m.account_id).subject_id,
                        source_sha=blob.sha256,model=spec.name,version=spec.revision,config=config.model_dump_json()))
        ids.append(job.id)
    db.commit()
    return {"ids":ids}


def context(db,key):
    run=db.get(Analysis,key)
    if not run:
        raise HTTPException(404,"分析记录不存在")
    job=db.get(Work,key)
    media=db.get(Media,job.media_id)
    if not accessible(db,media) or media.account_id!=run.account_id or db.get(Account,media.account_id).subject_id!=run.subject_id:
        raise HTTPException(403,"媒体已过期或归属已变化")
    if db.get(MediaBlob,media.blob_id).sha256!=run.source_sha:
        raise HTTPException(409,"来源已变化")
    return run,job,media


@router.get("/runs")
def runs(db:DB,page:Annotated[int,Query(ge=1,le=1000000)]=1, cited:bool=False):
    query=select(Analysis,Work,Media).join_from(Analysis,Work).join_from(Work,Media)
    if cited:
        query=query.where(Analysis.job_id.in_(select(EvidenceRow.job_id).join(Citation)))
    total=db.scalar(select(func.count()).select_from(query.subquery()))
    items=[]
    for a,j,m in db.execute(query.order_by(Work.id.desc()).offset((page-1)*20).limit(20)):
        items.append(dict(id=j.id,filename=m.filename,kind=j.kind,model=a.model,version=a.version,
            device=a.device,state=j.state,message=j.message,created_at=j.created_at,attempt=j.attempt,
            locked=not accessible(db,m) or db.get(Account,m.account_id).subject_id!=a.subject_id))
    return {"items":items,"total":total}


@router.get("/runs/{key}")
def detail(key:Key,db:DB):
    run,job,m=context(db,key)
    item=db.get(RawItem,m.item_id) if m.item_id else None
    expiry=min((v for v in (m.expires_at,item.expires_at if item else None) if v), default=None)
    rows=db.execute(select(EvidenceRow,Citation).outerjoin(Citation)
                    .where(EvidenceRow.job_id==key).order_by(EvidenceRow.id))
    return dict(id=key,media_id=m.id,account_id=m.account_id,subject_id=run.subject_id,filename=m.filename,
                source_sha=run.source_sha,external_id=item.external_id if item else None,expires_at=expiry,
                kind=job.kind,model=run.model,version=run.version,device=run.device,attempt=job.attempt,
                config=json.loads(run.config),completed_at=run.completed_at,state=job.state,
                evidence=[dict(id=r.id,text=r.text,locator=json.loads(r.locator),output_id=r.output_id,
                    warning=r.warning,input_sha=r.input_sha,note=c.note if c else None) for r,c in rows])


class Note(Strict):
    note:str=Field(max_length=300)


def evidence(db,key):
    db.execute(text("BEGIN IMMEDIATE"))
    row=db.get(EvidenceRow,key)
    if not row:
        raise HTTPException(404,"证据不存在")
    _,_,media=context(db,row.job_id)
    if row.output_id:
        source=db.get(Output,row.output_id)
        if not source or source.media_id!=media.id or source.sha256!=row.input_sha:
            raise HTTPException(409,"证据输入不匹配")
    return db.scalar(select(Citation).where(Citation.evidence_id==key))


@router.put("/evidence/{key}/citation")
def cite(key:Key,data:Note,db:DB):
    ref=evidence(db,key) or Citation(evidence_id=key)
    ref.note=data.note.strip()
    db.add(ref)
    db.commit()
    return {"evidence_id":key}


@router.delete("/evidence/{key}/citation",status_code=204)
def uncite(key:Key,db:DB):
    ref=evidence(db,key)
    if ref:
        db.delete(ref)
        db.commit()


@router.delete("/runs/{key}",status_code=204)
def remove(key:Key,db:DB):
    db.execute(text("BEGIN IMMEDIATE"))
    job=db.get(Work,key)
    if not job or not db.get(Analysis,key):
        raise HTTPException(404,"分析任务不存在")
    if job.state in ACTIVE:
        raise HTTPException(409,"请先取消任务")
    db.delete(job)
    db.commit()

