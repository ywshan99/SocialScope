from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import delete, select, text

from .api import DB
from .models import Media, RawItem

router = APIRouter(prefix="/api", tags=["授权与清理"])
Resource = Literal["media", "contents"]
Identifier = Annotated[int, Field(strict=True, gt=0, le=2**63-1)]


def normalize(value: datetime | None):
    if value is None:
        return None
    try:
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except OverflowError:
        raise HTTPException(422, "授权时间超出范围") from None


def expired(value):
    return bool(value and value <= normalize(datetime.now(timezone.utc)))


class Selection(BaseModel):
    ids: list[Identifier] = Field(min_length=1, max_length=200)


class Grant(Selection):
    expires_at: AwareDatetime | None
    confirmed: Literal[True]


def targets(db, kind, ids):
    model = Media if kind == "media" else RawItem
    db.execute(text("BEGIN IMMEDIATE"))
    rows = db.scalars(select(model).where(model.id.in_(ids))).all()
    if len(rows) != len(set(ids)):
        raise HTTPException(404, "部分记录已不存在，请刷新后重试")
    return model, rows


@router.patch("/{kind}/authorization")
def authorize(kind: Resource, data: Grant, db: DB):
    _, rows = targets(db, kind, data.ids)
    for row in rows:
        row.expires_at = normalize(data.expires_at)
    db.commit()
    return {"updated": len(rows)}


@router.post("/{kind}/batch-delete")
def batch_delete(kind: Resource, data: Selection, db: DB):
    model, rows = targets(db, kind, data.ids)
    db.execute(delete(model).where(model.id.in_(data.ids)))
    db.commit()
    return {"deleted": len(rows)}

