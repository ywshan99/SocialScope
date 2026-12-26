import json
from collections import Counter
from datetime import date
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import select, text

from ..api import DB, Key
from ..ai.contracts import Settings, Strict
from ..ai.providers import settings
from ..models import Account, ModelSetting, RawItem, Semantic, Work, now
from ..permissions import Identifier, expired
from ..worker import ACTIVE
from .engine import enabled, verify, version
from .runtime import providers
from .sources import snapshot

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
    for key in db.scalars(scope(body.subject_id)).all():
        data = snapshot(db, key)
        row = db.get(Semantic, key)
        if not data:
            skipped += 1
            continue
        if row:
            state = db.get(Work, row.job_id).state
            if (row.fingerprint == data["fingerprint"] and row.models == version()
                    and state in (*ACTIVE, "done")):
                continue
            db.delete(row)
            db.flush()
        job = Work(kind="semantic", state="paused" if paused else "queued")
        db.add(job)
        db.flush()
        db.add(Semantic(item_id=key, job_id=job.id, fingerprint=data["fingerprint"],
                        models=version(), config=settings(db, "llm").model_dump_json(),
                        expires_at=data["expires_at"]))
        jobs.append(job.id)
        if len(jobs) == 200:
            break
    db.commit()
    return dict(ids=jobs, skipped=skipped)


def current(db, row):
    if row and row.vector and row.models == version() and not expired(row.expires_at):
        data = snapshot(db, row.item_id)
        if data and data["fingerprint"] == row.fingerprint:
            data.update(claims=verify(json.loads(row.claims), data["parts"]), job_id=row.job_id,
                        review=row.review, reviewed_at=row.reviewed_at, device=row.device, models=row.models)
            return data


def group(items, vectors):
    # Leader clustering. Each proposed match directly supports the edge shown.
    pairs = []
    assigned = {}
    # Keep identical complete bodies together even when different media shift their vectors.
    first = {}
    copies = {}
    for i, x in enumerate(items):
        if x["body_hash"]:
            root = first.setdefault(x["body_hash"], i)
            if root != i:
                copies[i] = root
    for i, item in enumerate(items):
        if i in copies:
            continue
        scores = vectors[i+1:] @ vectors[i]
        for j, score in enumerate(scores, i+1):
            if j in assigned or (i in assigned and copies.get(j) != i) or copies.get(j, i) != i:
                continue
            exact = item["body_hash"] and item["body_hash"] == items[j]["body_hash"]
            if score < .80 and not exact:
                continue
            assigned[j] = assigned.get(i, i)
            pairs.append(dict(left=item["id"], right=items[j]["id"], score=round(float(score), 4),
                              cross=item["platform"] != items[j]["platform"],
                              reason="同文" if exact else "疑似重复" if score >= .93 else "语义相近"))
    return len(set(assigned.values())), pairs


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
    items, vectors = [], []
    active = failed = missing = 0
    for key in db.scalars(scope(body.subject_id)):
        row = db.get(Semantic, key)
        data = current(db, row)
        if not data:
            state = db.get(Work, row.job_id).state if row else None
            active += int(state in ACTIVE)
            failed += int(state == "failed")
            missing += int(state not in ACTIVE)
            continue
        if body.platform and data["platform"] != body.platform:
            continue
        stamp = data["published"][:10]
        if (body.start and stamp < body.start) or (body.end and (not stamp or stamp > body.end)):
            continue
        vector = np.frombuffer(row.vector, dtype="<f4")
        if vector.shape != (512,) or not np.isfinite(vector).all():
            raise HTTPException(409, "向量损坏，请清除并重建")
        if key == body.similar:
            target = vector
        items.append(data)
        vectors.append(vector)
    if body.similar and not any(x["id"] == body.similar for x in items):
        raise HTTPException(404, "所选内容已失效或不在当前范围")
    expires_at = min((x["expires_at"] for x in items if x["expires_at"]), default=None)
    eligible = [i for i,x in enumerate(items) if x["review"] != "rejected"]
    included = [items[i] for i in eligible]
    groups, pairs = group(included, np.array([vectors[i] for i in eligible]))
    topics = Counter(c["text"] for x in included for c in x["claims"] if c["kind"] == "主题")
    if target is not None:
        for x,v in zip(items, vectors):
            x["score"] = round(float(v @ target), 4)
        items = sorted((x for x in items if x["id"] != body.similar), key=lambda x: -x["score"])
    if expired(expires_at):
        raise HTTPException(409, "检索期间授权到期，请刷新")
    start = (body.page-1)*12
    return dict(total=len(items), items=items[start:start+12], active=active, missing=missing,
                failed=failed, topics=topics.most_common(6), clusters=groups, pairs=pairs[:50],
                matches=len(pairs), expires_at=expires_at)


@router.put("/{key}/review")
def review(key: Key, body: Review, db: DB):
    db.execute(text("BEGIN IMMEDIATE"))
    row = db.get(Semantic, key)
    if not current(db, row) or row.job_id != body.job_id:
        raise HTTPException(409, "结果已失效，请刷新")
    row.review, row.reviewed_at = body.status, now()
    db.commit()
    return {"review": body.status}


@router.delete("/{key}/{job_id}", status_code=204)
def clear(key: Key, job_id: Key, db: DB):
    db.execute(text("BEGIN IMMEDIATE"))
    row = db.get(Semantic, key)
    if not row or row.job_id != job_id:
        raise HTTPException(409, "索引已变化")
    db.delete(row)
    db.commit()

