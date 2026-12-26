from typing import Annotated, Literal
from urllib.parse import unquote
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select
from starlette.concurrency import run_in_threadpool

from .api import DB, Key
from .permissions import expired
from .importer import MAX_BYTES, ingest, apply_records
from .offline import FORMATS, collect, mapping_from, registry
from .models import Account, RawItem, Revision, Subject

router = APIRouter(prefix="/api", tags=["授权内容"])
FilterId = Annotated[int | None, Query(gt=0, le=2**63-1)]


@router.post("/accounts/{key}/imports", openapi_extra={
    "requestBody": {"required": True, "content": {"application/octet-stream": {
        "schema": {"type": "string", "format": "binary"}}}}})
async def upload(key: Key, request: Request, db: DB,
                 x_filename: Annotated[str, Header(max_length=2400)],
                 x_authorization_basis: Annotated[Literal["own", "permitted"], Header()]):
    name,data = await read_upload(request,x_filename,(".json",".csv"))
    return await run_in_threadpool(ingest, db, key, name, x_authorization_basis, data)


async def read_upload(request, filename, formats):
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "请以二进制文件上传")
    name = unquote(filename).strip()
    if (len(name) > 240 or any(c in "/\\:" or not c.isprintable() for c in name)
            or not name.lower().endswith(formats)):
        raise HTTPException(422, "请检查文件名及支持的文件格式")
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > MAX_BYTES:
            raise HTTPException(413, "文件大小不能超过 5 MiB")
        data.extend(part)
    return name,bytes(data)


def check_target(db, key, expected):
    record = db.get(Account,key)
    if not record:
        raise HTTPException(404,"平台账号不存在")
    if (record.subject_id,record.updated_at)!=expected:
        raise HTTPException(409,"账号信息已变化，请刷新后重新预检")
    handle = record.handle
    db.rollback()
    return handle


@router.post("/accounts/{key}/imports/{phase}")
async def staged_upload(key: Key, phase: Literal["preview","confirm"], request: Request,
                        response: Response, db: DB,
                        x_filename: Annotated[str,Header(max_length=2400)],
                        x_authorization_basis: Annotated[Literal["own","permitted"],Header()],
                        x_subject_id: Annotated[int,Header(gt=0,le=2**63-1)],
                        x_account_revision: Annotated[str,Header(min_length=1,max_length=64)],
                        x_field_map: Annotated[str|None,Header(max_length=6000)] = None,
                        x_preview_token: Annotated[str|None,Header(pattern=r"^[0-9a-f]{64}$")] = None,
                        x_import_policy: Annotated[Literal["new","update"],Header()] = "new"):
    response.headers["Cache-Control"] = "no-store"
    if phase=="confirm" and not x_preview_token:
        raise HTTPException(422,"请先完成导入预检")
    expected = (x_subject_id,x_account_revision)
    handle = await run_in_threadpool(check_target,db,key,expected)
    mapping = mapping_from(x_field_map)
    name,data = await read_upload(request,x_filename,FORMATS)
    # Request-local capability. Never use a file name, platform key or client-supplied connector.
    permission_ref = uuid4().hex
    collector = await run_in_threadpool(registry.collectors["offline_export"],data,name,mapping,
                                        handle,permission_ref)
    records,skipped = await collect(collector,handle,permission_ref)
    return await run_in_threadpool(apply_records,db,key,name,x_authorization_basis,data,records,skipped,
                                    phase=phase,token=x_preview_token,mapping=mapping,expected=expected,
                                    ignored=collector.ignored,only_new=x_import_policy=="new")


@router.get("/contents")
def contents(db: DB, account_id: FilterId = None, subject_id: FilterId = None,
             q: Annotated[str, Query(max_length=120)] = "",
             page: Annotated[int, Query(ge=1, le=10000000)] = 1,
             size: Annotated[int, Query(ge=1, le=100)] = 20):
    query = (select(RawItem.id, RawItem.external_id, RawItem.account_id, RawItem.version,
                    RawItem.updated_at, RawItem.expires_at, Revision.title, Revision.published_at,
                    func.substr(Revision.text, 1, 180).label("preview"),
                    Account.platform, Account.handle, Subject.name.label("subject"))
             .select_from(RawItem).join(Revision).join(Account, Account.id == RawItem.account_id)
             .join(Subject).where(Revision.version == RawItem.version))
    if account_id:
        query = query.where(RawItem.account_id == account_id)
    if subject_id:
        query = query.where(Subject.id == subject_id)
    if q.strip():
        from .models import now
        query = query.where((RawItem.expires_at == None) | (RawItem.expires_at > now()))
        query = query.where(or_(*(column.contains(q.strip(), autoescape=True) for column in
                                 (Revision.title, Revision.text, RawItem.external_id))))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(RawItem.updated_at.desc(), RawItem.id.desc())
                      .offset((page-1)*size).limit(size)).mappings()
    items = []
    for row in rows:
        data = dict(row)
        data["expired"] = expired(row.expires_at)
        if data["expired"]:
            data.update(title="", preview="", published_at="")
        items.append(data)
    return {"total": total, "items": items}


def lookup(db, key):
    item = db.get(RawItem, key)
    if not item:
        raise HTTPException(404, "内容不存在或已删除")
    return item


@router.get("/contents/{key}")
def detail(key: Key, db: DB, version: Annotated[int | None, Query(gt=0, le=2**63-1)] = None):
    item = lookup(db, key)
    if expired(item.expires_at):
        raise HTTPException(403, "内容授权已到期")
    revision = db.get(Revision, (key, version or item.version))
    if revision is None:
        raise HTTPException(404, "版本不存在")
    return {"external_id": item.external_id, "account_id": item.account_id,
            "latest": item.version, "revision": revision}


@router.delete("/contents/{key}", status_code=204)
def delete(key: Key, db: DB):
    db.delete(lookup(db, key))
    db.commit()


