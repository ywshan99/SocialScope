"""Manual, one-hop mappings between two reviewed evidence anchors."""
from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import select, text

from ..ai.contracts import Strict
from ..api import DB, Key
from ..models import Semantic, TopicAlias
from ..permissions import expired, Identifier
from ..semantic.engine import current

router = APIRouter()


class Owner(Strict):
    subject_id: Identifier


class Merge(Owner):
    source_job: Identifier
    target_job: Identifier
    source_revision: int = Field(ge=0)
    target_revision: int = Field(ge=0)


def topic_of(data):
    for claim in data["claims"]:
        if claim["kind"] == "主题":
            part = data["parts"][claim["part"]]
            return claim["text"], dict(kind=part["kind"], offset=part["offset"] + claim["start"],
                                      evidence=part.get("evidence"), run=part.get("run"), sha=part["sha"])
    return None, None


def anchor(db, owner, job):
    row = db.scalar(select(Semantic).where(Semantic.job_id == job, Semantic.review == "approved"))
    data = current(db, row, references_only=True)
    if data and data["subject_id"] == owner:
        name, source = topic_of(data)
        if name:
            return dict(name=name, source=source, **{k:data[k] for k in
                ("id","job_id","version","revision","expires_at","fingerprint","platform")})


def rules(db, owner):
    cache = {}
    result = []
    for rule in db.scalars(select(TopicAlias).where(TopicAlias.subject_id == owner).order_by(TopicAlias.id)):
        for key in (rule.source_job, rule.target_job):
            if key not in cache:
                cache[key] = anchor(db, owner, key)
        a,b = cache[rule.source_job],cache[rule.target_job]
        if a and b:
            result.append(dict(id=rule.id, created_at=rule.created_at, original=a, canonical=b))
    return result


@router.post("/aliases")
def create(body: Merge, db: DB):
    db.execute(text("BEGIN IMMEDIATE"))
    a = anchor(db, body.subject_id, body.source_job)
    b = anchor(db, body.subject_id, body.target_job)
    if not a or not b or (a["revision"],b["revision"]) != (body.source_revision,body.target_revision):
        raise HTTPException(409, "主题来源或审核已变化，请刷新")
    existing = rules(db, body.subject_id)
    if a["name"] == b["name"] or any(
        r["original"]["name"] in (a["name"], b["name"]) or r["canonical"]["name"] == a["name"]
        for r in existing):
        raise HTTPException(409, "不能重复或连续归并，请先撤销冲突的规则")
    if expired(a["expires_at"]) or expired(b["expires_at"]):
        raise HTTPException(409, "主题来源已到期")
    rule = TopicAlias(**body.model_dump(exclude={"source_revision","target_revision"}))
    db.add(rule)
    db.flush()
    key = rule.id
    db.commit()
    return {"id": key}


@router.post("/aliases/{key}/remove")
def remove(key: Key, body: Owner, db: DB):
    db.execute(text("BEGIN IMMEDIATE"))
    rule = db.get(TopicAlias, key)
    if not rule or rule.subject_id != body.subject_id:
        raise HTTPException(404, "规则已不存在")
    db.delete(rule)
    db.commit()
    return {"id": key}
