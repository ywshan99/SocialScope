import json
from datetime import date
import pytest
from fastapi import HTTPException
from app.trends.analysis import aggregate, periods
from test_media import c, headers
from test_semantic import real, scope, search
from test_ai import wait_for

BASE = "/api/trends"


def report(c, **args):
    response = c.post(BASE+"/report", json={**scope,**args})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_calendar_edges():
    assert periods(date(2024,2,28),date(2024,3,1),"day")[1] == "2024-02-29"
    assert periods(date(2025,12,31),date(2026,1,1),"week") == ["2025-12-29"]
    assert periods(date(2025,12,31),date(2026,1,1),"month") == ["2025-12-01","2026-01-01"]
    with pytest.raises(HTTPException):
        periods(date(2024,1,1),date(2026,1,1),"day")


def test_statistics_and_trace():
    rows = [dict(id=i,platform=name,topic=topic,chars=length,question=i==1,body_hash=body,
                 weekday=day-1,hour=10,stamp=f"2026-06-0{day}T10:00:00+08:00",cross=None)
            for i,(name,topic,length,body,day) in enumerate([
                ("甲","花",5,"a",1),("乙","花",5,"a",1),("甲","树",25,"b",6),("乙",None,7,"c",6)])]
    result = aggregate(rows,"","","day")
    assert result["counts"] == [2,0,0,0,0,2]
    assert result["stats"]["median_chars"] == 6
    assert result["stats"]["weekend"] == 2
    assert result["stats"]["median_gap"] == 0
    assert result["platforms"][0]["median_gap"] == 120
    assert result["stats"]["with_topic"] == 3
    assert result["cross_groups"] == 1
    assert sum(map(sum,result["heat"])) == 4
    assert result["topics"][0]["series"] == [2,0,0,0,0,0]
    assert {x["label"] for x in result["findings"]} >= {"发布高点","主题变化","跨平台同文","正文长度"}
    assert all(set(f["ids"]) <= set(range(4)) and f["ids"] for f in result["findings"])


@pytest.mark.parametrize("bad", [dict(subject_id=True),dict(start="2025-02-29"),
    dict(start="2026-01-01",end="2025-01-01"),dict(offset=5),dict(unit="invalid"),dict(tool="do"),dict(platforms=["foreign"])])
def test_invalid(c,bad):
    assert c.post(BASE+"/report",json={**scope,**bad}).status_code==422


def test_empty(c):
    data = report(c)
    assert data["excluded"]["undated"]==1 and not data["records"]
    assert c.post(BASE+"/export", json=dict(scope=scope,token=data["token"],format="txt")).status_code==409
    assert c.post(BASE+"/report",json={"subject_id":999}).status_code==404


@real
def test_approved_export_and_revocation(c):
    c.post("/api/accounts",json=dict(platform="另一个平台",handle="3",subject_id=1)).raise_for_status()
    for i in (1,2,3):
        rows = [dict(external_id="123",text="😀西湖骑行，你喜欢摄影吗？",published_at="2026-05-31T18:00:00Z")]
        c.post(f"/api/accounts/{i}/imports",headers=headers("demo.json"),content=json.dumps(rows).encode()).raise_for_status()
    keys = c.post("/api/semantic/jobs",json=scope).json()["ids"]
    wait_for(c,keys[-1])
    assert report(c)["excluded"]["unapproved"]==2
    for item in search(c)["items"]:
        c.put(f"/api/semantic/{item['id']}/review",json=dict(job_id=item["job_id"],status="approved")).raise_for_status()
    d=report(c)
    assert d["stats"]["count"]==2 and d["cross_groups"]==1 and d["heat"][0][2]==2
    assert d["periods"]==["2026-06-01"]
    assert report(c,offset=0)["periods"]==["2026-05-31"]
    assert report(c,platforms=["test"])["stats"]["count"]==1
    assert not report(c,end="2026-05-31")["records"]
    assert not report(c,subject_id=2)["records"]
    row=d["records"][0]
    ref={k:row[k] for k in ("job_id","revision","version")}
    path=BASE+f"/source/{row['id']}"
    assert c.post(path,json=dict(ref,subject_id=2)).status_code==409
    assert "西湖" in c.post(path,json=dict(ref,**scope)).json()["text"]
    payload=dict(scope=scope,token=d["token"],format="json")
    export=c.post(BASE+"/export",json=payload)
    assert export.json()["token"]==d["token"]
    assert "证据目录" in c.post(BASE+"/export",json=dict(payload,format="txt")).text
    assert c.post(BASE+"/export",json=dict(payload,scope=dict(scope,offset=0))).status_code==409
    c.put(f"/api/semantic/{row['id']}/review",json=dict(job_id=row["job_id"],status="rejected",revision=row["revision"])).raise_for_status()
    assert c.post(path,json=dict(ref,**scope)).status_code==409
    assert c.post(BASE+"/export",json=payload).status_code==409
    other=report(c)["records"][0]
    c.patch("/api/contents/authorization",json=dict(ids=[other["id"]],confirmed=True,expires_at="2020-01-01T00:00:00Z")).raise_for_status()
    assert not report(c)["records"]



@real
def test_media_topic_and_deletion(c):
    from test_ai import sample, submit
    from test_media import send
    entries = [dict(external_id="123", text="湖边摄影笔记", published_at="2026-12-25T05:00:00Z")]
    c.post("/api/accounts/1/imports", headers=headers("example.json"),
           content=json.dumps(entries).encode()).raise_for_status()
    send(c, data=sample(), query="?item_id=1").raise_for_status()
    run = submit(c, "/api/ai/jobs/ocr")
    job = c.post("/api/semantic/jobs",json=scope).json()["ids"][0]
    wait_for(c, job)
    data = search(c)["items"][0]
    topic = next(i for i,claim in enumerate(data["claims"]) if claim["kind"]=="主题")
    part = next(i for i,p in enumerate(data["parts"]) if p.get("run")==run and "2026" in p["text"])
    if data["claims"][topic]["text"] != "2026":
        c.put(f"/api/semantic/1/claims/{topic}", json=dict(job_id=job, revision=0,
              part=part, text="2026")).raise_for_status()
    change = search(c)["items"][0]["revision"]
    c.put("/api/semantic/1/review",json=dict(job_id=job,revision=change,status="approved")).raise_for_status()
    d = report(c)
    record = d["records"][0]
    assert record["topic"] == "2026" and record["source"]["run"] == run
    assert record["source"]["evidence"] == data["parts"][part]["evidence"]
    c.delete(f"/api/ai/runs/{run}").raise_for_status()
    assert not report(c)["records"]
    assert c.post(BASE+"/export",json=dict(scope=scope,token=d["token"],format="txt")).status_code==409

