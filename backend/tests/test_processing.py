import io
import sqlite3
import time
import wave
from threading import Event

import av
from PIL import Image
from fastapi.testclient import TestClient

from app.main import app
from app.pipeline import PIPELINES, Pipeline
from test_media import c, send


def video_with_audio():
    out = io.BytesIO()
    with av.open(out, "w", format="mp4") as container:
        video = container.add_stream("libx264", rate=10)
        video.width, video.height = 160, 120
        video.codec_context.gop_size = 5
        audio = container.add_stream("aac", rate=16000)
        audio.layout = "mono"
        for i in range(20):
            frame = av.VideoFrame.from_image(Image.new("RGB",(160,120),(i*10,80,160)))
            for packet in video.encode(frame):
                container.mux(packet)
            sound = av.AudioFrame(format="s16",layout="mono",samples=1600)
            sound.sample_rate = 16000
            sound.pts = i*1600
            sound.planes[0].update(bytes(3200))
            for packet in audio.encode(sound):
                container.mux(packet)
        for stream in (video,audio):
            for packet in stream.encode():
                container.mux(packet)
    return out.getvalue()


def wait(c, key, state="done"):
    for _ in range(120):
        job = next(j for j in c.get("/api/jobs").json()["items"] if j["id"]==key)
        if job["state"] == state:
            return job
        if job["state"]=="failed":
            break
        time.sleep(.06)
    raise AssertionError(job)


def test_outputs(c):
    assert send(c,ext="mp4",data=video_with_audio()).status_code==200
    send(c)
    send(c,ext="wav")
    assert c.post("/api/jobs/prepare",json={"ids":[1,2,3]}).status_code==202
    for key in range(1,4):
        assert wait(c,key)["progress"]==100
    output = c.get("/api/media/1/outputs").json()
    assert output["metadata"]["keyframes"] >= 2
    assert output["metadata"]["audio_codec"]=="aac"
    assert c.get("/api/media/2/outputs").json()["metadata"]["width"]==64
    assert c.get("/api/media/3/outputs").json()["metadata"]["sample_rate"]==16000
    assert {"cover","thumbnail","keyframe","audio"} == {f["kind"] for f in output["files"]}
    for f in output["files"]:
        url = f'/api/outputs/{f["id"]}/file'
        data = c.get(url).content
        if f["kind"]=="audio":
            with wave.open(io.BytesIO(data)) as track:
                assert track.getframerate()==16000 and track.getnframes()>=31000
            assert c.get(url,headers={"Range":"bytes=10-25"}).content==data[10:26]
        else:
            Image.open(io.BytesIO(data)).verify()
    assert c.get("/api/storage").json()["derived"]>0
    c.post("/api/jobs/audit")
    assert "数据库检查通过" in wait(c,4)["message"]
    assert c.post("/api/storage/clear",json={"ids":[1,2,3]}).status_code==200
    assert c.get("/api/storage").json()["derived"]==0
    assert c.get(url).status_code==404
    assert c.get("/api/media/1/file").status_code==200


def test_controls(c,monkeypatch):
    send(c)
    entered,release = Event(),Event()
    original = PIPELINES["prepare"]
    def block(*args):
        entered.set()
        release.wait(5)
        return original.run(*args)
    monkeypatch.setitem(PIPELINES,"prepare",Pipeline(original.accepts,original.required,block))
    c.post("/api/jobs/prepare",json={"ids":[1]})
    assert entered.wait(5)
    assert c.post("/api/jobs/1/pause").status_code==200
    assert c.post("/api/jobs/prepare",json={"ids":[1]}).json()["skipped"]==1
    assert c.post("/api/storage/clear",json={"ids":[1]}).status_code==409
    assert c.post("/api/jobs/1/cancel").status_code==200
    assert c.post("/api/jobs/1/resume").status_code==409
    release.set()
    c.post("/api/jobs/prepare?paused=true",json={"ids":[1]})
    assert wait(c,2,"paused")["attempt"]==0
    assert c.post("/api/jobs/2/resume").status_code==200
    wait(c,2)
    assert wait(c,1,"cancelled")["state"]=="cancelled"


def test_corrupt_retry(c,tmp_path):
    send(c)
    with sqlite3.connect(tmp_path/"test.db") as db:
        digest = db.execute("SELECT sha256 FROM media_blobs").fetchone()[0]
        db.execute("UPDATE media_blobs SET sha256='bad'")
    c.post("/api/jobs/audit")
    assert "文件异常 1" in wait(c,1,"failed")["message"]
    c.post("/api/jobs/prepare",json={"ids":[1]})
    wait(c,2,"failed")
    with sqlite3.connect(tmp_path/"test.db") as db:
        db.execute("UPDATE media_blobs SET sha256=?", (digest,))
    assert c.post("/api/jobs/2/retry").status_code==200
    assert wait(c,2)["attempt"]==2
    assert c.post("/api/jobs/2/retry").status_code==409


def test_revocation_and_delete(c):
    send(c,query="?item_id=1")
    c.post("/api/jobs/prepare",json={"ids":[1]})
    wait(c,1)
    file_id=c.get("/api/media/1/outputs").json()["files"][0]["id"]
    c.patch("/api/contents/authorization",json={"ids":[1],"confirmed":True,"expires_at":"2001-01-01T00:00:00Z"})
    assert c.get(f"/api/outputs/{file_id}/file").status_code==403
    assert c.get("/api/media/1/outputs").status_code==403
    assert c.post("/api/jobs/prepare",json={"ids":[1]}).status_code==403
    c.delete("/api/contents/1")
    assert c.get("/api/jobs").json()["total"]==0
    assert c.get("/api/storage").json()["derived"]==0


def test_recovery(tmp_path):
    from app.db import Base, make_engine, session
    from sqlalchemy.orm import Session
    from app.models import Work
    engine = make_engine(tmp_path/"restart.db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Work(kind="audit",state="running",attempt=1),Work(kind="audit",state="paused")])
        db.commit()
    def temporary():
        with Session(engine) as db:
            yield db
    old = app.state.engine
    app.state.engine = engine
    app.dependency_overrides[session] = temporary
    try:
        with TestClient(app) as client:
            assert wait(client,1)["attempt"]==2
            assert wait(client,2,"paused")["progress"]==0
    finally:
        app.state.engine = old
        app.dependency_overrides.clear()
        engine.dispose()



def test_compact(c):
    send(c,ext="wav")
    c.post("/api/jobs/prepare",json={"ids":[1]})
    wait(c,1)
    c.post("/api/storage/clear",json={"ids":[1]})
    before=c.get("/api/storage").json()
    assert c.post("/api/storage/compact",json={"confirmed":False}).status_code==422
    assert c.post("/api/storage/compact",json={"confirmed":True}).status_code==200
    after=c.get("/api/storage").json()
    assert after["reusable"]==0 and after["database"]<=before["database"]
    assert c.get("/api/media/1/file").content.startswith(b"RIFF")


def test_plans(c):
    send(c,ext="mp4",data=video_with_audio())
    assert c.get("/api/media/1/pipelines").json()["plans"]["ocr"]["missing"]==["keyframe"]
    c.post("/api/jobs/prepare",json={"ids":[1]})
    wait(c,1)
    plans=c.get("/api/media/1/pipelines").json()["plans"]
    assert all(not p["missing"] for p in plans.values())
    assert plans["ocr"]["inputs"][0]["timestamp_ms"]==0
    assert plans["transcription"]["inputs"][0]["kind"]=="audio"
    assert plans["multimodal"]["inputs"][0]["kind"]=="source"
    enabled = [p["kind"] for p in c.get("/api/pipelines").json() if p["enabled"]]
    assert "prepare" in enabled and "ocr" in enabled and "multimodal" not in enabled

