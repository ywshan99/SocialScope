import json
from datetime import date, timedelta
import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.semantic.sources import snapshot
from app.semantic.batch import prefetch
from app.trends import suggestions
from app.trends.analysis import aggregate
from app.trends.report import stream
from app.trends.routes import Scope,build
from benchmark_trends import media_samples
from blind_review import prepare,summarize
from test_media import c, headers


def test_focus_paging_exclusions(monkeypatch):
    rows = [dict(raw_topic=str(i),job_id=i) for i in range(1,517)]
    data = dict(records=rows,aliases=[dict(original={"name":"1"},canonical={"name":"2"})])
    def scores(name, others):
        assert name=="516" and name not in others and "1" not in others
        return iter([.8]*len(others))
    monkeypatch.setattr(suggestions,"against",scores)
    first = suggestions.candidates(data,516)
    second = suggestions.candidates(data,516,2)
    assert first["compared"]==512 and first["pages"]==2 and first["total"]==514
    assert len(first["pairs"])==12 and len(second["pairs"])==2
    assert all(p["source"]==516 for p in first["pairs"]+second["pairs"])
    assert not {p["target"] for p in first["pairs"]} & {p["target"] for p in second["pairs"]}
    for job,page in [(1,1),(2,1),(517,1),(516,3),(None,2)]:
        with pytest.raises(HTTPException):
            suggestions.candidates(data,job,page)


def test_focus_invalid_argument(c):
    for bad in (dict(focus_job=True),dict(page=0),dict(page="2")):
        body=dict(scope={"subject_id":1},token="0"*64,**bad)
        assert c.post("/api/trends/suggestions",json=body).status_code==422


def test_sparse_and_truncated_series():
    rows = [dict(id=i,platform="测试",topic=str(i),chars=7,question=False,body_hash=None,
                 weekday=i%7,hour=8,cross=None,stamp=(date(2026,1,1)+timedelta(days=i)).isoformat()+"T08:00:00+08:00")
            for i in range(145)]
    def stats(mode):
        return aggregate([dict(r) for r in rows],"","","day",mode=mode)
    full=stats("full")
    compact=stats("compact")
    assert compact["topic_count"]==145 and compact["topics"]==full["topics"][:100]
    assert compact["findings"]==full["findings"]
    assert json.loads(b"".join(stream(stats("stream"),"json")))==json.loads(json.dumps(full))


def test_report_tokens_across_modes(c):
    with Session(c.app.state.engine) as db:
        scope=Scope(subject_id=1,start="2026-01-03",end="2026-01-04",compare=True)
        tokens=set()
        for mode in ("full","compact","stream"):
            tokens.add(build(db,scope,mode=mode)["token"])
            db.rollback()
        assert len(tokens)==1


def test_long_tail_and_frame_metadata(c):
    from app.models import Media, Analysis, Output
    rows=[dict(external_id="123",text="春天的湖面。"*2100+"最后一个段落。")]
    c.post("/api/accounts/1/imports",headers=headers("long.json"),content=json.dumps(rows).encode()).raise_for_status()
    with Session(c.app.state.engine) as db:
        media_samples(db,1,1,frames=36)
        db.get(Media,1).account_id=1
        db.get(Analysis,2).account_id=1
        db.flush()
        full=snapshot(db,1)
        assert any(p["kind"]=="关键帧" for p in full["parts"])
        last=len(full["parts"])-1
        partial=snapshot(db,1,media_rows=prefetch(db,[1])[1],chunk_indices={0, last})
        assert partial["fingerprint"]==full["fingerprint"]
        assert partial["parts"][last]==full["parts"][last]
        assert partial["parts"][25] is None
        db.get(Output,1).sha256="changed"
        db.flush()
        assert snapshot(db,1,media_rows=prefetch(db,[1])[1]) is None


def test_offline_workbooks(tmp_path):
    source=tmp_path/"samples.jsonl"
    sample=dict(left="</script><script>bad()</script>",right="B",kind="copy",platform="cross",frequency=1)
    source.write_text(json.dumps(sample)+"\n"+json.dumps(dict(sample,left="C")),encoding="utf8")
    out=tmp_path/"review"
    prepare(out,source)
    with pytest.raises(FileExistsError):
        prepare(out,source)
    index=out/"private.json"
    private=json.loads(index.read_text(encoding="utf8"))
    ballots=[]
    for reviewer in ("A","B"):
        html=(out/f"review-{reviewer}.html").read_text(encoding="utf8")
        assert sample["left"] not in html and "connect-src 'none'" in html
        assert all(row[reviewer] in html and row["AB".replace(reviewer,"")] not in html for row in private["items"])
        ballot=out/f"{reviewer}.json"
        votes={row[reviewer]:"yes" for row in private["items"]}
        if reviewer=="B":
            votes[next(iter(votes))]="unsure"
        ballot.write_text(json.dumps(dict(batch=private["batch"],reviewer=reviewer,votes=votes)),encoding="utf8")
        ballots.append(ballot)
    stats=summarize(index,*ballots)
    assert stats["consensus"]==1
    assert stats["groups"]["copy/platform/cross"]["unsure"]==1
    assert stats["groups"]["copy/frequency/low"]["metrics"]["kappa"] is None
    with pytest.raises(ValueError):
        summarize(index,ballots[0],ballots[0])
    ballots[0].write_text("{}",encoding="utf8")
    with pytest.raises(ValueError):
        summarize(index,*ballots)
