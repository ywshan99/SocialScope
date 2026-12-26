import json

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session
from app.trends.routes import build, Scope
from app.trends.comparison import changes, features
from test_media import c, headers
from test_semantic import real, scope, search
from test_trends import report, BASE
from test_ai import wait_for


@pytest.mark.parametrize("options", [
    dict(compare=True),dict(baseline_start="2025-01-01"),
    dict(compare=True,start="0001-01-01",end="0001-01-01"),
    dict(compare=True,start="2026-01-02",end="2026-01-03",baseline_start="2026-01-01"),
])
def test_invalid_periods(c,options):
    assert c.post(BASE+"/report",json=dict(scope,**options)).status_code==422


def test_empty_periods(c):
    d = report(c,compare=True,start="2024-03-01",end="2024-03-02")
    assert d["previous"]["periods"] == ["2024-02-28","2024-02-29"]
    assert d["changes"]["percent"] is None
    assert report(c,compare=True,start="2024-03-01",end="2024-03-02",
                  baseline_start="2024-01-01")["previous"]["end"] == "2024-01-02"


def test_signals():
    assert all(features("这里！\n #摄影","春天").values())
    assert not any(features("C#\n  ","").values())
    a = dict(topic="花",platform="甲")
    b = dict(topic=None,platform="乙")
    v = changes(dict(records=[a]),dict(records=[a,b]))
    assert v["percent"] == 100 and v["topics"][0]["points"] == -50
    assert changes(dict(records=[]),dict(records=[a]))["topics"][0]["points"] is None


@real
def test_merge_and_revoke(c):
    rows = [dict(external_id=str(i),text=value,published_at=f"2026-01-0{i}T08:00:00Z")
            for i,value in enumerate(["杭州西湖骑行，沿湖拍摄日落。","山中露营，搭好帐篷看银河。"],1)]
    c.post("/api/accounts/1/imports",headers=headers("demo.json"),content=json.dumps(rows).encode()).raise_for_status()
    keys = c.post("/api/semantic/jobs",json=scope).json()["ids"]
    wait_for(c,keys[-1])
    for r in search(c)["items"]:
        c.put(f"/api/semantic/{r['id']}/review",json=dict(job_id=r["job_id"],status="approved")).raise_for_status()
    args = dict(compare=True,start="2026-01-02",end="2026-01-02")
    statements = []
    with Session(c.app.state.engine) as db:
        event.listen(db.connection(), "before_cursor_execute", lambda *args: statements.append(1))
        original = build(db, Scope(**scope, **args))
    assert len(statements) <= 4
    assert original["token"] == report(c,**args)["token"]
    a,b = original["previous"]["records"][0],original["records"][0]
    assert a["topic"] and b["topic"] and a["topic"] != b["topic"]
    snap = dict(scope=original["scope"], token=original["token"])
    compact = c.post(BASE+"/report?compact=true",json=snap["scope"]).json()
    assert compact["token"] == snap["token"] and "file_sha" not in compact["records"][0]
    page = dict(scope,records=[{k:r[k] for k in ("id","job_id","version","revision")} for r in (a,b)])
    result = c.post(BASE+"/evidence",json=page)
    assert [x["file_sha"] for x in result.json()] == [a["file_sha"],b["file_sha"]]
    assert c.post(BASE+"/evidence",json=dict(page,subject_id=2)).status_code==409
    pairs = c.post(BASE+"/suggestions",json=snap).json()["pairs"]
    assert len(pairs)==1 and {pairs[0]["source"],pairs[0]["target"]} == {a["job_id"],b["job_id"]}
    assert report(c,**args)["token"]==snap["token"]
    payload = dict(scope,source_job=a["job_id"],target_job=b["job_id"],
                   source_revision=a["revision"],target_revision=b["revision"])
    url = BASE+"/aliases"
    for invalid in [dict(subject_id=2),dict(target_revision=0)]:
        assert c.post(url,json=dict(payload,**invalid)).status_code==409
    key = c.post(url,json=payload).json()["id"]
    assert c.post(url,json=payload).status_code==409
    assert c.post(url,json=dict(payload,source_job=b["job_id"],target_job=a["job_id"],
        source_revision=b["revision"],target_revision=a["revision"])).status_code==409
    assert c.post(BASE+"/suggestions",json=snap).status_code==409
    d = report(c,**args)
    assert d["previous"]["records"][0]["raw_topic"] == a["topic"]
    assert d["changes"]["topics"] == [dict(name=b["topic"],before=1,after=1,delta=0,points=0)]
    assert len(report(c,merged=False,**args)["changes"]["topics"])==2
    body = dict(scope=d["scope"],format="txt",token=d["token"])
    assert "基期报告" in c.post(BASE+"/export",json=body).text
    path = url+f"/{key}/remove"
    assert c.post(path,json=dict(subject_id=2)).status_code==404
    c.post(path,json=scope).raise_for_status()
    assert c.post(BASE+"/export",json=body).status_code==409
    c.post(url,json=payload).raise_for_status()
    c.put(f"/api/semantic/{a['id']}/review",json=dict(job_id=a["job_id"],revision=a["revision"],status="rejected")).raise_for_status()
    assert c.post(BASE+"/evidence",json=page).status_code==409
    assert not report(c)["aliases"]
    from app.models import TopicAlias
    with Session(c.app.state.engine) as db:
        assert db.query(TopicAlias).count() == 0
    only_prior = report(c,compare=True,start="2026-01-03",end="2026-01-03")
    assert only_prior["changes"]["percent"] == -100
    assert c.post(BASE+"/export",json=dict(scope=only_prior["scope"],format="txt",
        token=only_prior["token"])).status_code == 200
