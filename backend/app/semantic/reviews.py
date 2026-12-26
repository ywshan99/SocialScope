"""Append-only history scoped to the currently authorized analysis generation."""
import json
from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select

from ..ai.contracts import Strict
from ..models import ReviewEvent, now
from ..permissions import Identifier
from .engine import verify


class Correction(Strict):
    job_id: Identifier
    revision: int = Field(ge=0)
    part: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=193)


def revision(db, job_id):
    return db.scalar(select(ReviewEvent.id).where(ReviewEvent.job_id == job_id)
                     .order_by(ReviewEvent.id.desc()).limit(1)) or 0


def record(db, row, expected, status, index=None, before=None, after=None):
    if (expected or 0) != revision(db, row.job_id):
        raise HTTPException(409, "审核记录已更新，请刷新后重试")
    stamp = now()
    db.add(ReviewEvent(job_id=row.job_id, created_at=stamp, claim_index=index,
                       previous=json.dumps(before, ensure_ascii=False),
                       replacement=json.dumps(after, ensure_ascii=False),
                       old_status=row.review, new_status=status))
    row.review, row.reviewed_at = status, stamp
    db.commit()


def correct(db, row, data, index, body):
    claims = data["claims"]
    if not 0 <= index < len(claims) or body.part >= len(data["parts"]):
        raise HTTPException(422, "结论或证据编号无效")
    old = claims[index]
    value = body.text.strip()
    start = data["parts"][body.part]["text"].find(value)
    if not value or start < 0 or (old["kind"] != "摘要" and len(value) > 20):
        raise HTTPException(422, "请选择证据中的连续原文，主题和关键词最多 20 字")
    updated = dict(kind=old["kind"], text=value, start=start, part=body.part)
    if updated == old:
        raise HTTPException(422, "结论没有发生变化")
    claims[index] = updated
    row.claims = json.dumps(verify(claims, data["parts"]), ensure_ascii=False)
    record(db, row, body.revision, "pending", index, old, updated)


def events(db, job, before):
    stmt = select(ReviewEvent).where(ReviewEvent.job_id == job)
    if before:
        stmt = stmt.where(ReviewEvent.id < before)
    return [dict(id=e.id, time=e.created_at, index=e.claim_index,
                 previous=json.loads(e.previous), replacement=json.loads(e.replacement),
                 old_status=e.old_status, new_status=e.new_status)
            for e in db.scalars(stmt.order_by(ReviewEvent.id.desc()).limit(30))]

