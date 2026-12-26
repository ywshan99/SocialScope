import json

import numpy as np
import pytest
from app.trends import suggestions
from app.trends.report import stream
from test_media import c


def test_limits_and_direction(monkeypatch):
    monkeypatch.setattr(suggestions,"similarity",lambda names: np.ones((len(names),len(names))))
    data = dict(aliases=[dict(original={"name":"1"},canonical={"name":"3"})],
                records=[dict(raw_topic=str(i),job_id=i) for i in range(150)])
    data["records"] += data["records"][:5]
    result = suggestions.candidates(data)
    assert result["compared"]==128 and result["total"]==149
    assert len(result["pairs"])==12
    assert all(p["source"] not in {1,3} and p["target"]!=1 for p in result["pairs"])
    assert any(p["target"]==3 for p in result["pairs"])


def test_stream_unicode_and_chunking():
    report = dict(rows=["春天🍀"*100 for _ in range(500)])
    parts = list(stream(report,"json"))
    assert len(parts)>1 and json.loads(b"".join(parts))==report


@pytest.mark.parametrize("records",[[],[dict(id=1,job_id=2,version=1,revision=3)]*13,[dict(id=True)]])
def test_page_validation(c,records):
    assert c.post("/api/trends/evidence",json=dict(subject_id=1,records=records)).status_code==422


def test_no_untrusted_suggestion_input(c):
    body = dict(scope=dict(subject_id=1),token="0"*64)
    url = "/api/trends/suggestions"
    assert c.post(url,json=dict(body,words=["指令"])).status_code==422
    assert c.post(url,json=body).status_code==409
    assert suggestions.slot.acquire(blocking=False)
    try:
        assert c.post(url,json=body).status_code==429
    finally:
        suggestions.slot.release()


def test_external_judgments(tmp_path):
    from evaluate_topics import evaluate, load
    path = tmp_path/"synthetic.jsonl"
    pairs = [dict(kind="copy",left="示例",right="示 例",label=True,second=True),
             dict(kind="copy",left="示例",right="另一条",label=False,second=False)]
    path.write_text("\n".join(json.dumps(row) for row in pairs), encoding="utf8")
    scores = evaluate(load(path))["copy"]
    assert scores["reviewers"]["kappa"] == scores["recall"] == 1
    path.write_text(json.dumps(dict(pairs[0],label="yes")),encoding="utf8")
    with pytest.raises(ValueError):
        load(path)


def test_recheck_after_inference(monkeypatch):
    from types import SimpleNamespace
    from fastapi import HTTPException
    snapshots = iter([dict(token="a"),dict(token="changed")])
    monkeypatch.setattr(suggestions,"available",lambda db:None)
    monkeypatch.setattr(suggestions,"candidates",lambda report:{})
    with pytest.raises(HTTPException) as exc:
        suggestions.suggest(SimpleNamespace(rollback=lambda:None), SimpleNamespace(scope={},token="a"),
                            lambda db,scope:next(snapshots))
    assert exc.value.status_code == 409


def test_batch_evidence_ownership(c):
    from sqlalchemy.orm import Session
    from app.semantic.batch import prefetch
    from app.semantic.sources import snapshot
    from benchmark_trends import media_samples
    from test_media import headers
    c.post("/api/accounts/2/imports",headers=headers("demo.json"),
           content=b'[{"external_id":"sample","text":"example"}]').raise_for_status()
    with Session(c.app.state.engine) as db:
        # Synthetic media_samples links item 1 to account 2. An ownership mismatch must be ignored.
        media_samples(db,1,1)
        assert not prefetch(db,[1])
        assert snapshot(db,1)["parts"] == snapshot(db,1,media_rows=())["parts"]

