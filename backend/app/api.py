from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import session
from .models import Account, Subject, RawItem, Revision, Media, MediaBlob, MediaTask, Work, Output, Analysis, Citation, EvidenceRow, ModelSetting, Semantic
from .schemas import AccountInput, AccountView, SubjectInput, SubjectView

router = APIRouter(prefix="/api")
DB = Annotated[Session, Depends(session)]
Key = Annotated[int, Path(gt=0, le=2**63-1)]


def required(db, model, key):
    row = db.get(model, key)
    if row is None:
        raise HTTPException(404, "分析对象不存在" if model is Subject else "平台账号不存在")
    return row


def save(db, row, payload):
    if isinstance(payload, AccountInput):
        required(db, Subject, payload.subject_id)
    for field, value in payload.model_dump().items():
        setattr(row, field, value)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.get("/health")
def health(db: DB):
    for model in (Subject, Account, RawItem, Revision, Media, MediaBlob, MediaTask, Work, Output, Analysis, Citation, EvidenceRow, ModelSetting, Semantic):
        db.execute(select(model).limit(1))
    return {"status": "ok"}


@router.get("/subjects", response_model=list[SubjectView])
def subjects(db: DB):
    return db.scalars(select(Subject).order_by(Subject.updated_at.desc())).all()


@router.post("/subjects", response_model=SubjectView, status_code=201)
def create_subject(data: SubjectInput, db: DB):
    return save(db, Subject(), data)


@router.get("/subjects/{key}", response_model=SubjectView)
def subject(key: Key, db: DB):
    return required(db, Subject, key)


@router.put("/subjects/{key}", response_model=SubjectView)
def update_subject(key: Key, data: SubjectInput, db: DB):
    return save(db, required(db, Subject, key), data)


@router.delete("/subjects/{key}", status_code=204)
def delete_subject(key: Key, db: DB):
    db.delete(required(db, Subject, key))
    db.commit()


@router.get("/accounts", response_model=list[AccountView])
def accounts(db: DB, subject_id: int | None = None):
    query = select(Account).order_by(Account.updated_at.desc())
    if subject_id is not None:
        if not 0 < subject_id < 2**63:
            raise HTTPException(422, "对象编号无效")
        query = query.where(Account.subject_id == subject_id)
    return db.scalars(query).all()


@router.post("/accounts", response_model=AccountView, status_code=201)
def create_account(data: AccountInput, db: DB):
    return save(db, Account(), data)


@router.get("/accounts/{key}", response_model=AccountView)
def account(key: Key, db: DB):
    return required(db, Account, key)


@router.put("/accounts/{key}", response_model=AccountView)
def update_account(key: Key, data: AccountInput, db: DB):
    return save(db, required(db, Account, key), data)


@router.delete("/accounts/{key}", status_code=204)
def delete_account(key: Key, db: DB):
    db.delete(required(db, Account, key))
    db.commit()





