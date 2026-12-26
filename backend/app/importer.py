"""Validate the complete export before acquiring the SQLite writer lock."""
import csv
import hashlib
import io
import re
import unicodedata
from urllib.parse import parse_qsl, urlsplit
import json
from datetime import datetime, timezone

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, TypeAdapter, ValidationError, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .permissions import expired
from .models import Account, RawItem, Revision, Subject, now

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 2000
URL = TypeAdapter(HttpUrl)


def sensitive(name):
    key = re.sub(r"[^\w]|_", "", unicodedata.normalize("NFKC",name).casefold())
    return any(x in key for x in ("cookie","token","password","passwd","secret","authorization",
                                  "credential","apikey","sessionid","privatekey","accesskey",
                                  "密钥","密码","令牌","凭证","口令")) or key in {"session","auth","signature","sig","key"}


class ExportRow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    external_id: str = Field(max_length=200)
    text: str = Field(max_length=100000)
    title: str = Field(default="", max_length=500)
    source_url: str = Field(default="", max_length=2048)
    published_at: str = ""
    modified_at: str = ""

    @field_validator("*")
    @classmethod
    def safe_string(cls, value):
        if "\x00" in value:
            raise ValueError()
        value.encode("utf-8")
        return value

    @field_validator("external_id", "text")
    @classmethod
    def not_empty(cls, value, info):
        if not value.strip():
            raise ValueError()
        return value.strip() if info.field_name == "external_id" else value

    @field_validator("source_url")
    @classmethod
    def valid_source(cls, value):
        if value:
            url = URL.validate_python(value)
            parts = urlsplit(value)
            if url.username or url.password or any(
                    sensitive(k) for field in (parts.query,parts.fragment)
                    for k,_ in parse_qsl(field,keep_blank_values=True)) :
                raise ValueError()
        return value

    @field_validator("published_at", "modified_at")
    @classmethod
    def utc(cls, value):
        if not value:
            return ""
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is None:
                raise ValueError()
            return stamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
        except OverflowError:
            raise ValueError() from None


def unique_keys(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError()
    return record


def parse(data: bytes, filename: str):
    try:
        content = data.decode("utf-8-sig")
        if filename.lower().endswith(".json"):
            rows = json.loads(content, object_pairs_hook=unique_keys)
            if not isinstance(rows, list):
                raise ValueError()
        else:
            rows = csv.DictReader(io.StringIO(content, newline=""), strict=True)
            names = rows.fieldnames or []
            if len(names) != len(set(names)) or not {"external_id", "text"} <= set(names):
                raise ValueError()
        seen = {}
        duplicates = 0
        for position, raw in enumerate(rows, 1):
            if position > MAX_ROWS:
                raise HTTPException(413, "每次最多导入 2000 条记录")
            try:
                row = ExportRow.model_validate(raw)
            except ValidationError as exc:
                field = exc.errors(include_input=False)[0]["loc"]
                name = field[0] if field and field[0] in ExportRow.model_fields else "字段或结构"
                raise HTTPException(422, f"第 {position} 条记录的 {name} 无效，未写入任何内容") from None
            if row.external_id in seen:
                if seen[row.external_id][1] != row:
                    raise HTTPException(422, f"第 {position} 条与同文件内相同 ID 的记录冲突")
                duplicates += 1
            else:
                seen[row.external_id] = (position, row)
        if not seen:
            raise HTTPException(422, "文件没有内容记录")
        return seen, duplicates
    except (ValueError, csv.Error, RecursionError):
        raise HTTPException(422, "请检查 UTF-8 编码、JSON 数组或 CSV 表头及格式") from None


def ingest(db: Session, account_id: int, filename: str, authorization: str, data: bytes):
    records, skipped = parse(data, filename)
    return apply_records(db,account_id,filename,authorization,data,records,skipped)


def apply_records(db, account_id, filename, authorization, data, records, skipped, *,
                  phase="legacy", token=None, mapping=None, expected=None,
                  ignored=0, only_new=False):
    preview = phase == "preview"
    db.execute(text("BEGIN" if preview else "BEGIN IMMEDIATE"))
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(404, "平台账号不存在")
    if expected is not None and (account.subject_id,account.updated_at) != expected:
        raise HTTPException(409, "账号信息已变化，请刷新后重新预检")
    owner = db.get(Subject, account.subject_id)
    digest = hashlib.sha256(data).hexdigest()
    existing = {}
    keys = list(records)
    for offset in range(0, len(keys), 500):
        query = select(RawItem, Revision).join(Revision).where(
            RawItem.version == Revision.version, RawItem.account_id == account_id,
            RawItem.external_id.in_(keys[offset:offset+500]))
        existing.update((item.external_id, (item, rev)) for item, rev in db.execute(query))

    state = []
    added = updated = stale = protected = missing_dates = cleared = 0
    pending = []
    for key, (position, row) in records.items():
        fields = row.model_dump(exclude={"external_id"})
        missing_dates += int(not row.published_at)
        item = None
        if key in existing:
            item, prev = existing[key]
            state.append((item.id,item.version,item.updated_at,item.expires_at))
            if expired(item.expires_at):
                raise HTTPException(403, f"第 {position} 条内容授权已到期，请先更新授权")
            if all(getattr(prev, k) == v for k, v in fields.items()):
                skipped += 1
                continue
            if only_new:
                protected += 1
                continue
            if prev.modified_at and row.modified_at < prev.modified_at:
                stale += 1
                continue
            if prev.modified_at and row.modified_at == prev.modified_at:
                raise HTTPException(409, f"第 {position} 条修改时间相同但内容冲突，整批未写入")
            cleared += int(any(getattr(prev,k) and not v for k,v in fields.items()))
            updated += 1
        else:
            added += 1
        pending.append((key,item,position,fields))

    result = dict(added=added, updated=updated, skipped=skipped, stale=stale, file_sha256=digest)
    if phase != "legacy":
        from .models import Semantic, TopicAlias
        affected = [item.id for _,item,_,_ in pending if item]
        analyses = []
        for start in range(0,len(affected),400):
            analyses.extend(tuple(row) for row in db.execute(select(Semantic.job_id,Semantic.review,
                Semantic.reviewed_at).where(Semantic.item_id.in_(affected[start:start+400])).order_by(Semantic.job_id)))
        jobs = {row[0] for row in analyses}
        aliases = [rid for rid,a,b in db.execute(select(TopicAlias.id,TopicAlias.source_job,TopicAlias.target_job)
                   .where(TopicAlias.subject_id==owner.id).order_by(TopicAlias.id)) if a in jobs or b in jobs] if jobs else []
        result.update(protected=protected,ignored_fields=ignored,missing_dates=missing_dates,
                      cleared=cleared,affected_analyses=len(analyses),affected_rules=len(aliases),
                      updated_positions=[pos for _,item,pos,_ in pending if item][:20])
        # The digest binds the preview to the file, target, policy, revisions and dependent analyses.
        payload = [digest,filename,authorization,mapping,only_new,account.id,account.updated_at,
                   owner.id,owner.updated_at,state,analyses,aliases,result]
        snapshot = hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
        if preview:
            return dict(result,token=snapshot)
        if phase != "confirm" or not token or snapshot != token:
            raise HTTPException(409, "文件、账号、授权或现有数据已变化，请重新预检")

    stamp = now()
    revisions = []
    for key,item,position,fields in pending:
        if item is None:
            item = RawItem(account_id=account.id,external_id=key,version=1,created_at=stamp,updated_at=stamp)
            db.add(item)
        else:
            if expired(item.expires_at):
                raise HTTPException(403, "写入前授权已到期，整批未写入")
            item.version += 1
            item.updated_at = stamp
        revisions.append((item,position,fields))
    db.flush()
    for item,position,fields in revisions:
        db.add(Revision(item_id=item.id,version=item.version,imported_at=stamp,
                        filename=filename,file_sha256=digest,position=position,field_map=mapping,
                        authorization=authorization,platform=account.platform,handle=account.handle,
                        owner_name=owner.name,owner_id=owner.id,**fields))
    db.commit()
    return result
