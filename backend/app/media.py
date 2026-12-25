import hashlib
import re
from tempfile import TemporaryFile
from typing import Annotated, Literal
from urllib.parse import unquote

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .api import DB, Key
from .content import FilterId
from .media_store import LIMIT, scope, store
from .models import Account, RawItem, Media, MediaBlob, MediaTask, Output
from .permissions import normalize, expired

router = APIRouter(prefix="/api", tags=["媒体"])


@router.post("/accounts/{key}/media")
async def upload(key: Key, request: Request, db: DB,
                 x_filename: Annotated[str, Header(max_length=2400)],
                 x_authorization_basis: Annotated[Literal["own", "permitted"], Header()],
                 item_id: FilterId = None, expires_at: AwareDatetime | None = None):
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "请上传二进制文件")
    name = unquote(x_filename).strip()
    if not name or len(name)>240 or any(c in "/\\:" or not c.isprintable() for c in name):
        raise HTTPException(422, "文件名无效")
    until = normalize(expires_at)
    scope(db, key, item_id)
    db.rollback()
    task = MediaTask(account_id=key, item_id=item_id, filename=name)
    size = 0
    digest = hashlib.sha256()
    try:
        with TemporaryFile() as file:
            async for chunk in request.stream():
                size += len(chunk)
                if size > LIMIT:
                    raise HTTPException(413, "单个媒体不能超过 128 MiB")
                digest.update(chunk)
                await run_in_threadpool(file.write, chunk)
            return await run_in_threadpool(store, db, file, size, digest.hexdigest(),
                                           task, x_authorization_basis, until)
    except HTTPException as exc:
        db.rollback()
        if db.get(Account, key) and (not item_id or db.get(RawItem, item_id)):
            task.status, task.message = "failed", exc.detail
            db.add(task)
            db.commit()
        raise


@router.get("/media/tasks")
def history(db: DB):
    return db.scalars(select(MediaTask).order_by(MediaTask.id.desc()).limit(100)).all()


@router.get("/media")
def library(db: DB, item_id: FilterId = None, account_id: FilterId = None,
            kind: Literal["image","video","audio"] | None = None,
            page: Annotated[int, Query(ge=1, le=10000000)] = 1,
            q: Annotated[str, Query(max_length=120)] = "", overdue: bool = False):
    query = (select(Media, MediaBlob.mime, MediaBlob.size, MediaBlob.sha256, Account.handle,
                    Account.platform, RawItem.external_id, RawItem.expires_at.label("parent_until"))
             .select_from(Media).join(MediaBlob).join(Account, Account.id == Media.account_id)
             .outerjoin(RawItem, RawItem.id == Media.item_id))
    if item_id:
        query = query.where(Media.item_id == item_id)
    if account_id:
        query = query.where(Media.account_id == account_id)
    if kind:
        query = query.where(MediaBlob.mime.startswith(kind+"/"))
    if q:
        query = query.where(Media.filename.contains(q, autoescape=True))
    if overdue:
        from .models import now
        query = query.where((Media.expires_at <= now()) | (RawItem.expires_at <= now()))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = []
    rows = db.execute(query.order_by(Media.id.desc()).offset((page-1)*24).limit(24)).all()
    thumbs = dict(db.execute(select(Output.media_id,Output.id).where(
        Output.kind=="thumbnail", Output.media_id.in_([row.Media.id for row in rows]))).all())
    for row in rows:
        media = row.Media
        items.append({**{c.name: getattr(media, c.name) for c in Media.__table__.columns},
                      **{k:v for k,v in row._mapping.items() if k != "Media"},
                      "thumbnail": thumbs.get(media.id), "expired": expired(media.expires_at) or expired(row.parent_until)})
    files, size = db.execute(select(func.count(MediaBlob.id), func.sum(MediaBlob.size))).one()
    return {"items":items, "total":total, "files":files, "bytes":size or 0}


def bounds(header, size):
    if not header:
        return 0, size-1
    match = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", header)
    if match and any(match.groups()):
        a, b = match.groups()
        first = int(a) if a else max(0, size-int(b))
        last = min(int(b), size-1) if a and b else size-1
        if first <= last:
            return first, last
    raise HTTPException(416, "请求范围无效", headers={"Content-Range": f"bytes */{size}"})


@router.get("/media/{key}/file")
def stream(key: Key, request: Request, db: DB):
    media = db.get(Media, key)
    if not media:
        raise HTTPException(404, "媒体不存在")
    scope(db, media.account_id, media.item_id)
    if expired(media.expires_at):
        raise HTTPException(403, "媒体授权已到期")
    blob = db.get(MediaBlob, media.blob_id)
    return serve_blob(request,db,media,blob)


def serve_blob(request,db,media,blob):
    key = media.id
    table = blob.__tablename__
    size, mime, blob_id = blob.size, blob.mime, blob.id
    source_id = media.blob_id
    header = request.headers.get("range")
    first, last = bounds(header, size)
    headers = {"Accept-Ranges":"bytes", "Content-Length":str(last-first+1),
               "Cache-Control":"private, no-store", "X-Content-Type-Options":"nosniff",
               "Content-Security-Policy":"default-src 'none'; sandbox"}
    if header:
        headers["Content-Range"] = f"bytes {first}-{last}/{size}"
    engine = db.get_bind()
    db.close()  # Release the request connection before streaming.

    def chunks():
        offset = first
        while offset <= last:
            with Session(engine) as reader:
                reader.connection().exec_driver_sql("BEGIN")
                result = reader.execute(select(Media.expires_at, RawItem.expires_at)
                    .outerjoin(RawItem, RawItem.id==Media.item_id)
                    .where(Media.id==key, Media.blob_id==source_id)).first()
                if not result or any(expired(value) for value in result):
                    return
                if table=="media_outputs" and not reader.get(Output,blob_id):
                    return
                conn = reader.connection().connection.driver_connection
                with conn.blobopen(table, "data", blob_id, readonly=True) as source:
                    source.seek(offset)
                    data = source.read(min(512*1024, last-offset+1))
            offset += len(data)
            yield data

    return StreamingResponse(chunks(), status_code=206 if header else 200,
                             media_type=mime, headers=headers)



