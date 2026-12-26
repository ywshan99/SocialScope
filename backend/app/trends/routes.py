from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import Field
from sqlalchemy import and_, func, select, text

from ..ai.contracts import Strict
from ..api import DB, Key
from ..models import Account, RawItem, Media, ReviewEvent, Revision, Semantic, Subject, now
from ..permissions import expired, Identifier
from ..semantic.batch import prefetch
from ..semantic.engine import current
from ..semantic.sources import digest
from .aliases import router as alias_router, rules, topic_of
from .comparison import baseline, changes, features
from .analysis import aggregate
from .report import stream
from .suggestions import suggest

router = APIRouter(prefix="/api/trends", tags=["趋势与创作特征"])
router.include_router(alias_router)


class Scope(Strict):
    subject_id: Identifier
    platforms: list[Annotated[str, Field(min_length=1,max_length=40)]] = Field(default_factory=list,max_length=100)
    start: str = Field(default="", max_length=10)
    end: str = Field(default="", max_length=10)
    unit: Literal["auto","day","week","month"] = "auto"
    merged: bool = True
    compare: bool = False
    baseline_start: str = Field(default="", max_length=10)
    offset: int = Field(default=8, ge=0, le=8)


class Snapshot(Strict):
    scope: Scope
    token: str = Field(pattern=r"^[a-f0-9]{64}$")


class Recommendation(Snapshot):
    focus_job: Identifier | None = None
    page: int = Field(default=1, ge=1, le=100000)


class Export(Snapshot):
    format: Literal["txt","json"]


class EvidenceKey(Strict):
    id: Identifier
    job_id: Identifier
    version: Identifier
    revision: int = Field(ge=0)


class Page(Strict):
    subject_id: Identifier
    records: list[EvidenceKey] = Field(min_length=1, max_length=12)


class Reference(Strict):
    subject_id: Identifier
    job_id: Identifier
    version: Identifier
    revision: int = Field(ge=0)


def guard(deadline):
    if expired(deadline):
        raise HTTPException(409, "统计期间授权已到期，请刷新")


def publications(db, stmt):
    for batch in db.execute(stmt.execution_options(yield_per=64)).partitions(64):
        keys = [item.id for item, rev, _, entry, media, _ in batch
                if media and entry and entry.review == "approved" and rev.published_at and not expired(item.expires_at)]
        cached = prefetch(db, keys)
        for item, rev, account, entry, _, revision in batch:
            yield item, rev, account, entry, cached.get(item.id, ()), revision


def build(db, scope, *, mode="full"):
    try:
        for value in (scope.start,scope.end,scope.baseline_start):
            if value and date.fromisoformat(value).isoformat() != value:
                raise ValueError
        if scope.offset not in (0,8) or (scope.end and scope.start > scope.end):
            raise ValueError
    except ValueError:
        raise HTTPException(422, "请检查日期范围和时区") from None
    first, last = baseline(scope)
    db.execute(text("BEGIN"))
    subject = db.get(Subject, scope.subject_id)
    if not subject:
        raise HTTPException(404, "分析对象已不存在")
    zone = timezone(timedelta(hours=scope.offset))
    media = select(Media.id).where(Media.item_id == RawItem.id).exists()
    latest = select(func.max(ReviewEvent.id)).where(ReviewEvent.job_id == Semantic.job_id).scalar_subquery()
    stmt = (select(RawItem, Revision, Account, Semantic, media, latest).select_from(RawItem)
            .join(Account, RawItem.account_id == Account.id)
            .join(Revision, and_(Revision.item_id == RawItem.id, Revision.version == RawItem.version))
            .outerjoin(Semantic, Semantic.item_id == RawItem.id)
            .where(Account.subject_id == scope.subject_id, Revision.owner_id == scope.subject_id)
            .order_by(RawItem.id))
    if scope.platforms:
        allowed = set(db.scalars(select(Account.platform).where(Account.subject_id == subject.id)))
        if not set(scope.platforms).issubset(allowed):
            raise HTTPException(422, "平台不属于当前对象，请刷新筛选条件")
        stmt = stmt.where(Account.platform.in_(scope.platforms))
    rows = []
    prior = []
    aliases = rules(db, subject.id)
    mapping = {r["original"]["name"]:r["canonical"]["name"] for r in aliases} if scope.merged else {}
    deadline = min((r[k]["expires_at"] for r in aliases for k in ("original","canonical")
                    if r[k]["expires_at"]), default=None)
    prior_excluded = dict(unapproved=0, stale=0)
    excluded = dict(undated=0, unapproved=0, stale=0)
    for item,rev,account,entry,media_rows,revision in publications(db, stmt):
        if expired(item.expires_at):
            continue
        if not rev.published_at:
            excluded["undated"] += 1
            continue
        try:
            stamp = datetime.fromisoformat(rev.published_at).astimezone(zone)
        except (ValueError,OverflowError):
            excluded["undated"] += 1
            continue
        day = stamp.date().isoformat()
        earlier = scope.compare and first <= day <= last
        omissions = prior_excluded if earlier else excluded
        if not earlier and (day < scope.start or (scope.end and day > scope.end)):
            continue
        if not entry or entry.review != "approved":
            omissions["unapproved"] += 1
            continue
        data = current(db, entry, revision_id=revision or 0, media_rows=media_rows, references_only=True)
        if not data or data["subject_id"] != scope.subject_id:
            omissions["stale"] += 1
            continue
        limit = data["expires_at"]
        if limit and (not deadline or limit < deadline):
            deadline = limit
        topic, source = topic_of(data)
        target = prior if earlier else rows
        target.append(dict(id=item.id, **features(rev.text,rev.title), version=rev.version, account_id=account.id, platform=account.platform,
                         stamp=stamp.isoformat(timespec="microseconds"), weekday=stamp.weekday(), hour=stamp.hour,
                         chars=len("".join(rev.text.split())), question="？" in rev.text or "?" in rev.text,
                         raw_topic=topic, topic=mapping.get(topic,topic), source=source, cross=None, body_hash=data["body_hash"],
                         file_sha=rev.file_sha256, position=rev.position, job_id=entry.job_id,
                         revision=data["revision"], reviewed_at=entry.reviewed_at,
                         models=entry.models, fingerprint=entry.fingerprint))
    report = aggregate(rows,scope.start,scope.end,scope.unit,mode=mode)
    if scope.compare:
        previous = aggregate(prior,first,last,scope.unit,mode=mode)
        previous["excluded"] = prior_excluded
        report.update(previous=previous, changes=changes(previous,report))
    report.update(aliases=aliases, subject=subject.name, scope=scope.model_dump(), excluded=excluded,
                  expires_at=deadline, schema="SocialScope 0.12.0")
    # Hash record blocks instead of allocating an additional full JSON report.
    manifest = dict(report)
    for key, block in (("current", report), ("previous", report.get("previous"))):
        if block is None:
            continue
        rows = block["records"]
        target = manifest
        if key == "previous":
            target = manifest[key] = dict(block)
        # Every series is fully determined by topic and period in the ordered records.
        # Keep tokens identical for compact views, complete reports and sparse exports.
        target.pop("topics")
        target["records"] = [digest(rows[i:i+128]) for i in range(0,len(rows),128)]
    report["token"] = digest(manifest)
    report["generated_at"] = now()
    guard(deadline)
    return report


@router.post("/report")
def report(scope: Scope, db: DB, compact: bool = False):
    data = build(db, scope, mode="compact" if compact else "full")
    if compact:
        fields = ("id","version","job_id","revision","platform","period","weekday","hour","topic","raw_topic","cross","stamp")
        for block in (data, data.get("previous")):
            if block:
                for i, row in enumerate(block["records"]):
                    block["records"][i] = {k:row[k] for k in fields}
    result = JSONResponse(data, headers={"Cache-Control":"no-store"})
    guard(data["expires_at"])
    return result


@router.post("/suggestions")
def suggestions(body: Recommendation, db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return suggest(db, body, lambda session,scope: build(session,scope,mode="compact"))


@router.post("/evidence")
def evidence(body: Page, db: DB, response: Response):
    response.headers["Cache-Control"] = "no-store"
    db.execute(text("BEGIN"))
    results = []
    deadlines = []
    for ref in body.records:
        row = db.get(Semantic, ref.id)
        data = current(db, row, references_only=True) if row and row.review == "approved" else None
        if not data or data["subject_id"] != body.subject_id or any(
                data[k] != v for k,v in ref.model_dump().items()):
            raise HTTPException(409, "证据或审核已变化，请刷新报告")
        rev = db.get(Revision, (ref.id, ref.version))
        results.append(dict(id=ref.id, account_id=data["account_id"], chars=len("".join(rev.text.split())),
                            file_sha=rev.file_sha256, position=rev.position, models=row.models))
        if data["expires_at"]:
            deadlines.append(data["expires_at"])
    guard(min(deadlines,default=None))
    return results


@router.post("/source/{key}")
def source(key: Key, ref: Reference, db: DB, response: Response):
    db.execute(text("BEGIN"))
    row = db.get(Semantic, key)
    data = current(db, row, references_only=True) if row and row.review == "approved" else None
    if not data or any(data[k] != v for k,v in ref.model_dump().items()):
        raise HTTPException(409, "来源或审核已变化，请刷新报告")
    rev = db.get(Revision, (key,ref.version))
    topic, locator = topic_of(data)
    response.headers["Cache-Control"] = "no-store"
    guard(data["expires_at"])
    return dict(title=rev.title, text=rev.text, topic=topic, source=locator,
                expires_at=data["expires_at"], published=rev.published_at)


@router.post("/export")
def export(body: Export, db: DB):
    report = build(db, body.scope,mode="stream")
    if report["token"] != body.token or not (report["records"] or report.get("previous",{}).get("records")):
        raise HTTPException(409, "报告内容已变化或为空，请刷新后重试")
    db.rollback()  # Do not retain a read transaction while the client consumes the download.
    guard(report["expires_at"])

    def chunks():
        for chunk in stream(report, body.format):
            guard(report["expires_at"])
            yield chunk

    return StreamingResponse(chunks(), media_type="text/plain" if body.format=="txt" else "application/json",
                    headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
                             "Content-Disposition":f'attachment; filename="SocialScope-{body.token[:12]}.{body.format}"'})

