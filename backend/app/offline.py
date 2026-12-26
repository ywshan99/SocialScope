"""Explicit, file-only collector. No network, dynamic imports or path resolution."""
import csv
import io
import json
import re
from urllib.parse import unquote

from fastapi import HTTPException
from pydantic import ValidationError

from .extensions import Collector, Page, RawItem, Registry
from .importer import ExportRow, MAX_ROWS, unique_keys, sensitive

PAGE_SIZE = 100
FORMATS = (".json",".csv",".jsonl")
REQUIRED = {"external_id","text"}


def valid_name(name):
    return (isinstance(name,str) and 0<len(name)<=80 and name.strip()==name and
            name.isprintable() and not sensitive(name))


def mapping_from(value):
    if value is None:
        return None
    try:
        mapping = json.loads(unquote(value,errors="strict"),object_pairs_hook=unique_keys)
        if (not isinstance(mapping,dict) or not REQUIRED <= set(mapping) <= set(ExportRow.model_fields)
                or not all(valid_name(k) for k in mapping.values())
                or len(set(mapping.values())) != len(mapping)):
            raise ValueError
        return mapping
    except (ValueError, TypeError, RecursionError):
        raise HTTPException(422,"字段映射无效，请检查必填项、重复或敏感列") from None


def decode(data, filename, mapping):
    content = data.decode("utf-8-sig")
    if filename.lower().endswith(".csv"):
        rows = csv.DictReader(io.StringIO(content,newline=""),strict=True)
        names = rows.fieldnames or []
        if len(set(names))!=len(names):
            raise ValueError
    elif filename.lower().endswith(".jsonl"):
        rows = (json.loads(line,object_pairs_hook=unique_keys) for line in io.StringIO(content))
    else:
        rows = json.loads(content,object_pairs_hook=unique_keys)
        if not isinstance(rows,list):
            raise ValueError
    ignored = set()
    items = []
    known = set()
    for n,raw in enumerate(rows,1):
        if n>MAX_ROWS:
            raise HTTPException(413,"每次最多导入 2000 条记录")
        if (not isinstance(raw,dict) or len(raw)>80 or not all(valid_name(k) for k in raw)
                or any(not isinstance(v,str) for v in raw.values())):
            raise HTTPException(422,f"第 {n} 条字段无效，需平面字符串记录，请移除敏感列")
        known.update(raw)
        if len(known)>80:
            raise HTTPException(422,"文件字段数超过 80")
        if mapping is not None:
            ignored.update(raw.keys()-mapping.values())
            raw = {field:raw[name] for field,name in mapping.items() if name in raw}
        try:
            row = ExportRow.model_validate(raw)
        except ValidationError as exc:
            loc = exc.errors(include_input=False)[0]["loc"]
            field = loc[0] if loc and loc[0] in ExportRow.model_fields else "字段或结构"
            raise HTTPException(422,f"第 {n} 条记录的 {field} 无效，整批未写入") from None
        items.append(RawItem(row.external_id,row.source_url,"text",row.text,
                             row.title,row.published_at,row.modified_at))
    if not items or mapping and not set(mapping.values())<=known:
        raise HTTPException(422,"文件为空或所选字段不存在")
    return items,len(ignored)


class FileCollector(Collector):
    platform = "offline_export"

    def __init__(self, data, filename, mapping, handle, permission_ref):
        self.handle = handle
        self.scope = permission_ref
        try:
            self.items,self.ignored = decode(data,filename,mapping)
        except (csv.Error, ValueError, TypeError, RecursionError):
            raise HTTPException(422,"请检查 UTF-8、重复字段和文件结构") from None

    async def fetch(self, handle, *, permission_ref, cursor=None):
        if not permission_ref or permission_ref!=self.scope or handle!=self.handle:
            raise HTTPException(403,"文件读取范围与账号不一致")
        if cursor is not None and not re.fullmatch(r"[1-9][0-9]{0,3}",cursor):
            raise HTTPException(422,"无效的离线页码")
        start = int(cursor or 0)
        if start>=len(self.items) or start%PAGE_SIZE:
            raise HTTPException(422,"无效的离线页码")
        end = start+PAGE_SIZE
        return Page(tuple(self.items[start:end]),str(end) if end<len(self.items) else None)


registry = Registry()
registry.register(FileCollector)


async def collect(collector, handle, permission_ref):
    cursor = None
    position = skipped = 0
    records = {}
    while True:
        page = await collector.fetch(handle,permission_ref=permission_ref,cursor=cursor)
        for item in page.items:
            position += 1
            row = ExportRow(external_id=item.external_id,text=item.untrusted_content,
                            title=item.title,source_url=item.source_url,
                            published_at=item.published_at,modified_at=item.modified_at)
            if row.external_id in records:
                if row!=records[row.external_id][1]:
                    raise HTTPException(422,f"第 {position} 条与同文件内相同 ID 的记录冲突")
                skipped += 1
            else:
                records[row.external_id] = position,row
        cursor = page.next_cursor
        if not cursor:
            return records,skipped
