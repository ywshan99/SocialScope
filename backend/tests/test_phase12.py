import asyncio
import hashlib
import json
from urllib.parse import quote

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.offline import FileCollector
from app.models import Revision, Semantic, TopicAlias, Work
from test_content import registry, send

FIELDS = {"external_id":"编号","text":"正文","published_at":"发布时间"}
DATA = '编号,正文,发布时间,备注\n001,"首行\n次行",2026-06-10T00:00:00Z,忽略\n'.encode()


def request(c,data=DATA,*,name="授权.csv",mapping=FIELDS,policy="new",token=None,account=1,
            basis="own",confirm=False,owner=None):
    target = next(r for r in c.get("/api/accounts").json() if r["id"]==account)
    headers = {"Content-Type":"application/octet-stream","X-Filename":quote(name),
               "X-Subject-Id":str(owner or target["subject_id"]),"X-Account-Revision":target["updated_at"],
               "X-Authorization-Basis":basis,"X-Import-Policy":policy}
    if mapping is not None:
        headers["X-Field-Map"]=quote(json.dumps(mapping,ensure_ascii=False))
    if token:
        headers["X-Preview-Token"]=token
    action = "confirm" if confirm or token else "preview"
    return c.post(f"/api/accounts/{account}/imports/{action}",headers=headers,content=data)


def test_preflight_source_and_idempotency(registry):
    c=registry
    plan=request(c)
    assert plan.headers["cache-control"]=="no-store"
    assert plan.json()["added"]==1 and plan.json()["ignored_fields"]==1
    assert "首行" not in plan.text and "忽略" not in plan.text
    assert not c.get("/api/contents").json()["items"]
    assert request(c,confirm=True).status_code==422
    token=plan.json()["token"]
    assert request(c,token=token).json()["added"]==1
    assert request(c,token=token).status_code==409
    assert request(c).json()["skipped"]==1
    detail=c.get("/api/contents/1").json()
    assert detail["external_id"]=="001" and detail["revision"]["text"]=="首行\n次行"
    assert detail["revision"]["field_map"]==FIELDS
    assert detail["revision"]["file_sha256"]==hashlib.sha256(DATA).hexdigest()


@pytest.mark.parametrize("changed",[
    dict(data=DATA+b"\n"),dict(name="another.csv"),dict(account=2),dict(basis="permitted"),
    dict(policy="update"),dict(mapping=dict(FIELDS,title="备注"))])
def test_preview_binding(registry,changed):
    c=registry
    token=request(c).json()["token"]
    assert request(c,token=token,**changed).status_code==409
    assert c.get("/api/contents").json()["total"]==0


def test_rebind_and_stale(registry):
    c=registry
    token=request(c).json()["token"]
    c.put("/api/accounts/1",json=dict(subject_id=2,handle="x",platform="A")).raise_for_status()
    assert request(c,owner=1).status_code==409
    assert request(c,token=token).status_code==409
    assert c.get("/api/contents").json()["total"]==0


def test_protection_and_dependencies(registry):
    c=registry
    send(c,[dict(external_id="001",text="旧内容",title="旧标题"),dict(external_id="002",text="另一个")]).raise_for_status()
    with Session(c.app.state.engine) as db:
        db.add_all([Work(id=i,kind="semantic",state="done") for i in (1,2)])
        db.flush()
        db.add_all([Semantic(item_id=i,job_id=i,review="approved",fingerprint="fixture",models="fixture",
                             config="{}") for i in (1,2)])
        db.flush()
        db.add(TopicAlias(subject_id=1,source_job=1,target_job=2))
        db.commit()
    safe=request(c).json()
    assert safe["protected"]==1 and safe["affected_rules"]==0
    first=request(c,policy="update").json()
    assert first["updated_positions"]==[1] and first["cleared"]==1
    assert first["affected_analyses"]==first["affected_rules"]==1
    assert c.get("/api/contents/1").json()["latest"]==1
    with Session(c.app.state.engine) as db:
        db.get(Semantic,1).reviewed_at="changed"
        db.commit()
    assert request(c,policy="update",token=first["token"]).status_code==409
    plan=request(c,policy="update").json()
    assert request(c,policy="update",token=plan["token"]).json()["updated"]==1
    with Session(c.app.state.engine) as db:
        assert not db.get(Semantic,1) and db.get(Semantic,2)
        assert db.scalar(select(TopicAlias.id)) is None
        assert db.get(Revision,(1,1)).field_map is None
        assert db.get(Revision,(1,2)).field_map==FIELDS


@pytest.mark.parametrize("payload",[
    b'{"external_id":"1","text":"first","text":"secret"}',
    b'{"external_id":"1","text":"secret","access_token":"abc"}',
    b'{"external_id":"1","text":"secret","source_url":"https://example.com/?access_token=abc"}',
    b'{"external_id":"1","text":"secret","published_at":"invalid"}',
    b'{"external_id":"1","text":"secret"}\n\n{"external_id":"2","text":"second"}',
    b'{"external_id":1,"text":"secret"}',b'{"external_id":"1","text":null}'])
def test_invalid_jsonl(registry,payload):
    r=request(registry,payload,name="sample.jsonl",mapping=dict(external_id="external_id",text="text",
              source_url="source_url",published_at="published_at"))
    assert r.status_code==422 and "secret" not in r.text
    assert not registry.get("/api/contents").json()["total"]


def test_pages_and_atomicity(registry):
    c=registry
    rows=[json.dumps(dict(external_id=str(i),text="data")) for i in range(201)]
    def check(lines,**options):
        return request(c,"\n".join(lines).encode(),name="sample.jsonl",mapping=None,**options)
    assert check(rows+[json.dumps(dict(external_id="0",text="conflict"))]).status_code==422
    assert c.get("/api/contents").json()["total"]==0
    rows.append(rows[0])
    plan=check(rows).json()
    assert plan["added"]==201 and plan["skipped"]==1
    assert check(rows,token=plan["token"]).is_success
    assert c.get("/api/contents/201").json()["revision"]["position"]==201


def test_permission_and_cursor():
    plugin=FileCollector(b'[{"external_id":"r","text":"a"}]',"test.json",None,"name","local")
    for handle,ref,cursor in [("other","local",None),("name","wrong",None),("name","local","../")]:
        with pytest.raises(HTTPException):
            asyncio.run(plugin.fetch(handle,permission_ref=ref,cursor=cursor))



@pytest.mark.parametrize("name",["access_token","API-Key","session_id","Cookie","密码","Ｘ-Token"])
def test_sensitive_columns_cannot_be_ignored(registry,name):
    data=json.dumps([dict(编号="1",正文="text",**{name:"private"})]).encode()
    r=request(registry,data,name="test.json",mapping={"external_id":"编号","text":"正文"})
    assert r.status_code==422 and "private" not in r.text


def test_signed_url_in_both_paths(registry):
    row=dict(external_id="A",text="body",source_url="https://example.com/link?access_token=private")
    r=send(registry,[row])
    assert r.status_code==422 and "private" not in r.text
    r=request(registry,json.dumps([row]).encode(),name="file.json",mapping=None)
    assert r.status_code==422 and "private" not in r.text


@pytest.mark.parametrize("mapping",[
    {"external_id":"编号","text":"编号"},{"text":"正文"},
    {"external_id":"编号","text":"not_present"},{"external_id":"编号","text":"正文","unknown":"发布时间"}])
def test_map_rejected(registry,mapping):
    assert request(registry,mapping=mapping).status_code==422


def test_late_conflict_atomic(registry):
    data=[dict(external_id=str(i),text="new") for i in range(501)]
    plan=request(registry,json.dumps(data).encode(),name="sample.json",mapping=None,policy="update").json()
    send(registry,[dict(external_id="500",text="concurrent update")]).raise_for_status()
    result=request(registry,json.dumps(data).encode(),name="sample.json",mapping=None,policy="update",token=plan["token"])
    assert result.status_code==409
    assert registry.get("/api/contents").json()["total"]==1
