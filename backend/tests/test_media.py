import io
import wave
import sqlite3

import av
import pytest
from PIL import Image


def fixture_bytes(ext):
    out = io.BytesIO()
    if ext == "png":
        Image.new("RGB", (64, 48), "#3867ed").save(out, "PNG")
    elif ext == "wav":
        with wave.open(out, "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", ""))
            f.writeframes(bytes(64000))
    else:
        with av.open(out, mode="w", format="mp4") as f:
            stream = f.add_stream("libx264", rate=10)
            stream.width, stream.height = 160, 120
            for i in range(20):
                frame = av.VideoFrame.from_image(Image.new("RGB", (160,120), "#3867ed"))
                for packet in stream.encode(frame):
                    f.mux(packet)
            for packet in stream.encode():
                f.mux(packet)
    return out.getvalue()


@pytest.fixture
def c(client):
    for i in [1, 2]:
        client.post("/api/subjects",json={"name":str(i)})
        client.post("/api/accounts",json={"subject_id":i, "platform":"test","handle":str(i)})
    client.post("/api/accounts/1/imports", headers=headers("export.json"),
                content=b'[{"external_id":"123","text":"private"}]')
    return client


def headers(name):
    return {"Content-Type":"application/octet-stream", "X-Filename": name, "X-Authorization-Basis":"own"}


def send(c, account=1, ext="png", query="", data=None):
    return c.post(f"/api/accounts/{account}/media"+query, headers=headers("file."+ext),
                  content=fixture_bytes(ext) if data is None else data)


@pytest.mark.parametrize("ext,mime", [("png","image/png"),("wav","audio/wav"),("mp4","video/mp4")])
def test_preview(c, ext, mime):
    data = fixture_bytes(ext)
    assert send(c, ext=ext, data=data).json()["status"] == "added"
    url = "/api/media/1/file"
    r = c.get(url)
    assert r.headers["content-type"] == mime
    assert r.content == data
    for span, expected in [("2-14",data[2:15]),("-4",data[-4:]),("5-",data[5:])]:
        r = c.get(url, headers={"Range":"bytes="+span})
        assert r.status_code == 206
        assert r.content == expected
    r = c.get(url, headers={"Range":"bytes=123456789-"})
    assert r.status_code == 416 and r.headers["Content-Range"] == f"bytes */{len(data)}"


@pytest.mark.parametrize("parent", ["accounts","subjects","contents"])
def test_cleanup(c, tmp_path, parent):
    assert send(c, query="?item_id=1").json()["status"] == "added"
    assert send(c, query="?item_id=1").json()["status"] == "duplicate"
    assert send(c, 2).json()["status"] == "reused"
    r = c.get("/api/media").json()
    assert (r["total"],r["files"]) == (2,1)
    assert c.get("/api/media?item_id=1").json()["total"] == 1
    assert c.delete("/api/"+parent+"/1").status_code == 204
    assert c.get("/api/media/2/file").status_code == 200
    assert c.get("/api/media/1/file").status_code == 404
    assert c.post("/api/media/batch-delete",json={"ids":[2]}).status_code == 200
    assert c.get("/api/media/tasks").json() == []
    with sqlite3.connect(tmp_path / "test.db") as db:
        assert db.execute("SELECT count(*) FROM media_blobs").fetchone() == (0,)


def test_auth(c):
    assert send(c, 2, query="?item_id=1").status_code == 422
    assert send(c, query="?item_id=1").status_code == 200
    for kind in ["media", "contents"]:
        url = "/api/"+kind+"/authorization"
        grant = {"ids":[1],"expires_at":"2001-01-01T00:00:00Z","confirmed":True}
        assert c.patch(url, json=grant).status_code == 200
        assert c.get("/api/media/1/file").status_code == 403
        assert c.get("/api/media?overdue=true").json()["items"][0]["expired"]
        if kind == "contents":
            assert c.get("/api/contents/1").status_code == 403
            assert "private" not in c.get("/api/contents").text
            assert c.get("/api/contents?q=private").json()["total"] == 0
        assert c.patch(url, json={**grant,"expires_at":None}).status_code == 200
        assert c.get("/api/media/1/file").status_code == 200


def test_batch(c):
    send(c, query="?item_id=1")
    send(c, ext="wav", query="?item_id=1")
    assert c.post("/api/media/batch-delete", json={"ids":[1,3]}).status_code == 404
    assert c.get("/api/media").json()["total"] == 2
    assert c.post("/api/contents/batch-delete", json={"ids":[1]}).status_code == 200
    assert c.get("/api/media").json()["bytes"] == 0


def test_bad(c):
    assert send(c, data=b"<script>").status_code == 422
    assert send(c, ext="mp4", data=b"wrong").status_code == 422
    assert send(c, ext="svg", data=b"<svg/>").status_code == 422
    assert send(c, query="?expires_at=2020-01-01T00:00:00Z").status_code == 422
    assert len(c.get("/api/media/tasks").json()) == 4
    assert c.get("/api/media").json()["total"] == 0



def test_large_stream_and_expiry(c):
    data = io.BytesIO()
    with wave.open(data, "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(bytes(1250000))
    raw = data.getvalue()
    assert send(c, ext="wav", data=raw, query="?expires_at=2099-01-01T00:00:00Z").status_code == 200
    stream = c.get("/api/media/1/file", headers={"Range":"bytes=4096-1100000"})
    assert stream.content == raw[4096:1100001]
    assert c.get("/api/media?overdue=true").json()["total"] == 0
    assert c.patch("/api/media/authorization", json={"ids":[1],"confirmed":False,"expires_at":None}).status_code == 422


def test_duplicate_does_not_renew(c):
    send(c)
    c.patch("/api/media/authorization", json={"ids":[1],"confirmed":True,"expires_at":"2020-01-01T00:00:00Z"})
    assert send(c).json()["status"] == "duplicate"
    assert c.get("/api/media/1/file").status_code == 403
    assert send(c, account=2).json()["status"] == "reused"
    assert c.get("/api/media/2/file").status_code == 200
