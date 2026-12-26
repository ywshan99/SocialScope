from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import select, text

from ..api import DB, Key
from ..ai.contracts import Settings, Strict
from ..ai.providers import settings
from ..models import Account, ModelSetting, RawItem, Semantic, Work, ChunkIndex
from ..permissions import Identifier
from ..worker import ACTIVE
from .engine import compatible, current, enabled, version
from .runtime import providers
from .sources import snapshot
from .retrieval import group, ranked
from .reviews import Correction, correct, events, record

router = APIRouter(prefix="/api/semantic", tags=["语义分析"])


class Scope(Strict):
    subject_id: Identifier


class Search(Scope):
    query: str = Field(default="", max_length=200)
    platform: str = Field(default="", max_length=40)
    start: str = ""
    end: str = ""
    page: int = Field(default=1, ge=1, le=1000000)
    similar: Identifier | None = None


class Review(Strict):
    job_id: Identifier
    revision: int | None = Field(default=None, ge=0)
    status: Literal["pending", "approved", "rejected"]


@router.get("/models")
def models(db: DB):
    return dict(config=settings(db, "llm"), providers=[
        dict(name=s.name, version=s.revision, ready=s.ready()) for s in providers.items.values()])


@router.put("/models")
def configure(config: Settings, db: DB):
    db.merge(ModelSetting(kind="llm", config=config.model_dump_json()))
    db.commit()
    return config


def scope(subject):
    return select(RawItem.id).join(Account).where(Account.subject_id == subject).order_by(RawItem.id)


@router.post("/jobs", status_code=202)
def sync(body: Scope, db: DB, paused: bool = False):
    if not enabled(db):
        raise HTTPException(409, "请启用语义模型并检查本地权重")
    db.execute(text("BEGIN IMMEDIATE"))
    jobs = []
    skipped = 0
    model_version = version()
    config = settings(db, 'llm').model_dump_json()
    candidates = (scope(body.subject_id).add_columns(Semantic.models, Work.state, ChunkIndex.job_id)
                  .outerjoin(Semantic, Semantic.item_id == RawItem.id)
                  .outerjoin(Work, Semantic.job_id == Work.id)
                  .outerjoin(ChunkIndex, ChunkIndex.job_id == Work.id))
    for key, models, state, indexed in db.execute(candidates).all():
        if compatible(models) and (state in ACTIVE or (indexed and state == "done")):
            continue
        data = snapshot(db, key, include_chunks=False)
        row = db.get(Semantic, key)
        if not data:
            skipped += 1
            continue
        if row:
            if row.vector and row.fingerprint == data["fingerprint"] and compatible(models):
                task = db.get(Work, row.job_id)
                task.state = "paused" if paused else "queued"
                task.progress, task.message = 0, "等待补建分块"
                jobs.append(task.id)
                if len(jobs) == 200:
                    break
                continue
            db.delete(row)
            db.flush()
        job = Work(kind="semantic", state="paused" if paused else "queued")
        db.add(job)
        db.flush()
        db.add(Semantic(item_id=key, job_id=job.id, fingerprint=data["fingerprint"],
                        models=model_version, config=config,
                        expires_at=data["expires_at"]))
        jobs.append(job.id)
        if len(jobs) == 200:
            break
    db.commit()
    return dict(ids=jobs, skipped=skipped)


@router.post("/search")
def search(body: Search, db: DB):
    try:
        for value in (body.start, body.end):
            if value and date.fromisoformat(value).isoformat() != value:
                raise ValueError
        if body.end and body.start > body.end:
            raise ValueError
    except ValueError:
        raise HTTPException(422, "请检查日期范围") from None
    query = body.query.strip()
    target = None
    if body.similar and query:
        raise HTTPException(422, "请选择一种查询方式")
    if query:
        spec = providers.items["embedding"]
        if not settings(db, "llm").enabled or not spec.ready():
            raise HTTPException(409, "向量模型未启用或缺少权重")
        target = spec.infer(["为这个句子生成表示以用于检索相关文章：" + query])[0]
    db.execute(text("BEGIN"))
    return ranked(db, body, query, target, compatible, current)


@router.put("/{key}/review")
def review(key: Key, body: Review, db: DB):
    db.execute(text("BEGIN IMMEDIATE"))
    row = db.get(Semantic, key)
    if not current(db, row) or row.job_id != body.job_id:
        raise HTTPException(409, "结果已失效，请刷新")
    record(db, row, body.revision, body.status)
    return {"review": body.status}


@router.delete("/{key}/{job_id}", status_code=204)
def clear(key: Key, job_id: Key, db: DB):
    db.execute(text("BEGIN IMMEDIATE"))
    row = db.get(Semantic, key)
    if not row or row.job_id != job_id:
        raise HTTPException(409, "索引已变化")
    db.delete(row)
    db.commit()


@router.put("/{key}/claims/{index}")
def amend(key: Key, index: int, body: Correction, db: DB):
    db.execute(text("BEGIN IMMEDIATE"))
    row = db.get(Semantic, key)
    data = current(db, row)
    if not data or row.job_id != body.job_id:
        raise HTTPException(409, "分析结果已变化")
    correct(db, row, data, index, body)
    return {"review": "pending"}


@router.get("/{key}/history/{job_id}")
def history(key: Key, job_id: Key, db: DB, before: int | None = None):
    db.execute(text("BEGIN"))
    row = db.get(Semantic, key)
    if not current(db, row) or row.job_id != job_id:
        raise HTTPException(404, "分析结果不可用")
    if before is not None and not 0 < before < 2**63:
        raise HTTPException(422, "历史游标无效")
    return events(db, job_id, before)

