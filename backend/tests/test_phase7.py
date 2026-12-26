"""Phase 7 contracts and integration tests. All DB fixtures use tmp_path."""
import numpy as np
import pytest
from sqlalchemy.orm import Session
from sqlalchemy import select, func, delete

from app.main import app
from app.models import ChunkIndex, ReviewEvent, Semantic
from app.semantic.ranking import windows, calibrate, metrics, WIDTH, encode_chunks, blend
from app.semantic.retrieval import group, read_vector
from fastapi import HTTPException
from test_media import c
from test_semantic import post, API, scope, real, search
from test_ai import wait_for


@pytest.mark.parametrize("size", [1,192,193,100000])
def test_complete_offsets(size):
    text = ("😀段落测试。\n"*15000)[:size]
    end = 0
    for start, chunk in windows(text):
        assert chunk and len(chunk) <= WIDTH
        assert text[start:start+len(chunk)] == chunk and start <= end
        end = max(end, start + len(chunk))
    assert end == size


def test_batch_limits_and_reuse():
    calls = []
    def embed(inputs):
        calls.append(len(inputs))
        return np.ones((len(inputs),512))
    body = "字"*10000
    result = encode_chunks(body, embed, lambda *_:None)
    assert len(result) == len(list(windows(body)))
    assert max(calls) <= 16 and sum(calls) < len(result)
    with pytest.raises(HTTPException):
        read_vector(b"bad", "<f2")


def test_metrics():
    scores = [.92,.94,.91,.70]
    labels = [1,1,0,0]
    assert calibrate(labels,scores) == .92
    assert metrics(labels,scores,.93)["f1"] == pytest.approx(2/3)
    assert metrics(labels,scores,.80)["fp"] == 1
    assert metrics([0],[0],.95)["f1"] == 0
    assert blend(.4,.95,0) > blend(.5,.5,0)


def test_large_duplicate():
    items = [dict(id=i,platform=str(i),body_hash=str(i)) for i in range(3001)]
    items[-1]["body_hash"] = "0"
    vectors = np.random.default_rng(7).normal(size=(len(items),512)).astype("f4")
    vectors /= np.linalg.norm(vectors,axis=1,keepdims=True)
    groups, pairs = group(items,vectors)
    assert groups == 1 and pairs[-1]["reason"] == "同文" and pairs[-1]["cross"]


@real
def test_correction_history_backfill_and_cleanup(c):
    body = "😀展览活动现场记录。"*65 + "修补虫蛀的古书需要选择相似纤维的纸张。"
    post(c,1,body)
    job = c.post(API+"/jobs",json=scope).json()["ids"][0]
    wait_for(c,job)
    item = search(c,query="古籍修复")["items"][0]
    hit = item["hit"]
    assert "虫蛀" in hit["text"] and body[hit["offset"]:].startswith(hit["text"])
    part = len(item["parts"])-1
    route = API+"/1/claims/0"
    correction = dict(job_id=job,revision=0,part=part,text="虫蛀的古书")
    assert c.put(route,json=dict(correction,text="无出处")).status_code == 422
    assert c.put(route,json=dict(correction,part=9999)).status_code == 422
    assert c.put(route,json=dict(correction,job_id=job+1)).status_code == 409
    assert c.put(route,json=correction).is_success
    assert c.put(route,json=dict(correction,text="纸张")).status_code == 409
    changed = search(c)["items"][0]
    assert changed["claims"][0]["text"]=="虫蛀的古书" and changed["review"]=="pending"
    assert c.put(API+"/1/review",json=dict(job_id=job,status="approved",revision=0)).status_code == 409
    assert c.put(API+"/1/review",json=dict(job_id=job,status="approved",revision=changed["revision"])).is_success
    history = API+f"/1/history/{job}"
    events = c.get(history).json()
    assert [e["index"] for e in events]==[None,0]
    assert events[-1]["replacement"]["text"]=="虫蛀的古书"
    assert c.get(history+"?before="+str(events[0]["id"])).json()==events[1:]
    # Emulate a 006 row by removing only the new derived matrix.
    with Session(app.state.engine) as db:
        db.execute(delete(ChunkIndex))
        entry = db.get(Semantic, 1)
        entry.models = entry.models.replace("fusion-3","fusion-2")
        db.commit()
    assert search(c)["pending_chunks"]==1
    assert c.post(API+"/jobs",json=scope).json()["ids"]==[job]
    wait_for(c,job)
    result = search(c)
    assert result['items'][0]['review']=='approved'
    assert result['audit']==dict(pending=0,approved=1,rejected=0,corrected=1)
    assert c.get(history).json()==events
    post(c,1,"新版内容")
    assert c.get(history).status_code==404
    with Session(app.state.engine) as db:
        for table in (ChunkIndex, ReviewEvent):
            assert db.scalar(select(func.count()).select_from(table))==0

