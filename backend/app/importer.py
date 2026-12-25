"""Validate the complete export before acquiring the SQLite writer lock."""
import csv
import hashlib
import io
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
            if url.username or url.password:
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
    db.execute(text("BEGIN IMMEDIATE"))
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(404, "平台账号不存在")
    owner = db.get(Subject, account.subject_id)
    digest = hashlib.sha256(data).hexdigest()
    stamp = now()
    existing = {}
    keys = list(records)
    for offset in range(0, len(keys), 500):
        query = select(RawItem, Revision).join(Revision).where(
            RawItem.version == Revision.version, RawItem.account_id == account_id,
            RawItem.external_id.in_(keys[offset:offset+500]))
        existing.update((item.external_id, (item, rev)) for item, rev in db.execute(query))

    added = updated = stale = 0
    pending = []
    for key, (position, row) in records.items():
        fields = row.model_dump(exclude={"external_id"})
        if key in existing:
            item, prev = existing[key]
            if expired(item.expires_at):
                raise HTTPException(403, f"第 {position} 条内容授权已到期，请先更新授权")
            if all(getattr(prev, k) == v for k, v in fields.items()):
                skipped += 1
                continue
            if prev.modified_at and row.modified_at < prev.modified_at:
                stale += 1
                continue
            if prev.modified_at and row.modified_at == prev.modified_at:
                raise HTTPException(409, f"第 {position} 条修改时间相同但内容冲突，整批未写入")
            item.version += 1
            item.updated_at = stamp
            updated += 1
        else:
            item = RawItem(account_id=account.id, external_id=key, version=1,
                           created_at=stamp, updated_at=stamp)
            db.add(item)
            added += 1
        pending.append((item, position, fields))

    db.flush()
    for item, position, fields in pending:
        db.add(Revision(item_id=item.id, version=item.version, imported_at=stamp,
                        filename=filename, file_sha256=digest, position=position,
                        authorization=authorization, platform=account.platform, handle=account.handle,
                        owner_name=owner.name, owner_id=owner.id, **fields))
    db.commit()
    return dict(added=added, updated=updated, skipped=skipped, stale=stale, file_sha256=digest)


