import hashlib
import json
import sqlite3
from urllib.parse import quote

import pytest

C = "/api/contents"
ROW = {"external_id": "001", "text": "文本,含逗号\n第二行"}
STAMP = "2026-01-02T00:00:00Z"


@pytest.fixture
def registry(client):
    for i in [1, 2]:
        client.post("/api/subjects", json={"name": f"测试{i}"})
        assert client.post("/api/accounts", json={
            "platform": "测试平台", "handle": str(i), "subject_id": i}).status_code == 201
    return client


def send(client, data, name="导出.json", account=1, basis="own"):
    if not isinstance(data, bytes):
        data = json.dumps(data).encode()
    headers = {"Content-Type": "application/octet-stream", "X-Filename": quote(name)}
    if basis:
        headers["X-Authorization-Basis"] = basis
    return client.post(f"/api/accounts/{account}/imports", headers=headers, content=data)


def test_cross_format_and_history(registry):
    c = registry
    raw = 'external_id,text\r\n001,"文本,含逗号\n第二行"'.encode("utf-8-sig")
    result = send(c, raw, "导出.csv", basis="permitted")
    assert result.json()["added"] == 1
    assert send(c, [ROW, ROW]).json()["skipped"] == 2
    assert send(c, [dict(ROW, text="新内容"), dict(ROW, external_id="002")]).json()["updated"] == 1
    assert c.get(C).json()["total"] == 2
    assert c.get(C+"/1").json()["revision"]["text"] == "新内容"
    old = c.get(C+"/1?version=1").json()["revision"]
    assert old["filename"] == "导出.csv" and old["position"] == 1
    assert old["file_sha256"] == hashlib.sha256(raw).hexdigest()
    assert old["authorization"] == "permitted" and old["text"] == ROW["text"]
    assert c.get(C+"/1?version=3").status_code == 404


def test_stale_and_rollback(registry):
    c = registry
    assert send(c, [dict(ROW, modified_at=STAMP)]).status_code == 200
    for stamp in ("", "2026-01-01T00:00:00+08:00"):
        assert send(c, [dict(ROW, modified_at=stamp, text="旧")]).json()["stale"] == 1
    conflict = dict(ROW, modified_at="2026-01-02T08:00:00+08:00", text="冲突")
    assert send(c, [dict(ROW, external_id="2"), conflict]).status_code == 409
    assert c.get(C).json()["total"] == 1
    assert send(c, [dict(ROW, modified_at="2026-02-01T00:00:00Z")]).json()["updated"] == 1


def test_scope_and_search(registry):
    c = registry
    send(c, [ROW], account=2)
    send(c, [dict(ROW, title="100%", text="<script>test</script>")])
    assert c.get(C+"?q=%25").json()["total"] == 1
    assert c.get(C+"?account_id=2").json()["total"] == 1
    assert c.get(C+"?size=1&page=2").json()["items"][0]["account_id"] == 2
    c.put("/api/accounts/1", json={"platform":"平台", "handle":"1", "subject_id":2})
    assert c.get(C+"?subject_id=2").json()["total"] == 2
    assert c.get(C+"/2").json()["revision"]["owner_name"] == "测试1"


@pytest.mark.parametrize("path", [C+"/1", "/api/accounts/1", "/api/subjects/1"])
def test_cleanup(registry, tmp_path, path):
    send(registry, [ROW])
    send(registry, [dict(ROW, text="修订")])
    send(registry, [ROW], account=2)
    assert registry.delete(path).status_code == 204
    assert registry.get(C+"/1").status_code == 404
    with sqlite3.connect(tmp_path/"test.db") as db:
        assert db.execute("SELECT item_id FROM raw_revisions").fetchall() == [(2,)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize("bad", [
    b"\xff", b"[]", b"{}", b"[", [ROW, dict(ROW, text="another")],
    [ROW, {"secret":"private"}], [dict(ROW, source_url="javascript:alert(1)")],
    [dict(ROW, modified_at="2026-01-01")], [dict(ROW, text=" ")],
    b'[{"external_id":"1","text":"a","text":"b"}]',
])
def test_invalid_atomic(registry, bad):
    r = send(registry, bad)
    assert r.status_code == 422 and "private" not in r.text
    assert registry.get(C).json()["total"] == 0


def test_limits_and_authorization(registry):
    assert send(registry, [ROW], basis=None).status_code == 422
    assert send(registry, [ROW], basis="unknown").status_code == 422
    assert send(registry, [ROW], account=300).status_code == 404
    assert send(registry, [ROW], "../bad.json").status_code == 422
    assert send(registry, b"external_id,text,text\na,b,c", "x.csv").status_code == 422
    assert send(registry, b"external_id,text\na,b,c", "x.csv").status_code == 422
    assert send(registry, b"x"*(5*1024*1024+1)).status_code == 413
    assert send(registry, [ROW]*2001).status_code == 413

