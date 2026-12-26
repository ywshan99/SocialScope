"""Local, synthetic performance experiment. Does not read or write user records."""
import json
import tempfile
from pathlib import Path
from time import perf_counter

import numpy as np
from sqlalchemy import insert, event, select
from sqlalchemy.orm import Session

from app.db import Base, make_engine
from app.models import Account, Subject, RawItem, Revision, Semantic, Work, ChunkIndex
from app.semantic.engine import version
from app.semantic.retrieval import group
from app.semantic.routes import Search, search, current
from app.semantic.sources import snapshot
from app.semantic.runtime import BGE, ready, embed
from evaluate_semantic import CASES, DISTRACTORS


def run(size=5000):
    if not ready(BGE):
        raise RuntimeError("BGE unavailable")
    corpus = [s for _,s in CASES] + DISTRACTORS
    # Same short test text repeated for load generation, with real BGE vectors.
    vectors = embed(corpus)
    model = version()
    with tempfile.TemporaryDirectory() as folder:
        engine = make_engine(Path(folder)/"benchmark.db")
        Base.metadata.create_all(engine)
        try:
            with Session(engine) as db:
                db.add(Subject(id=1,name="压测样例",note=""))
                db.flush()
                db.add(Account(id=1,subject_id=1,platform="合成压测",handle="test",nickname=""))
                db.flush()
                ids = range(1,size+1)
                db.execute(insert(RawItem),[dict(id=i,external_id=str(i),account_id=1,version=1) for i in ids])
                db.execute(insert(Revision),[dict(item_id=i,version=1,text=corpus[i%len(corpus)],title="",
                    source_url="",published_at="",modified_at="",filename="test.json",file_sha256="sample",
                    position=i,authorization="own",platform="合成压测",handle="test",owner_name="压测样例",owner_id=1)
                    for i in ids])
                db.execute(insert(Work),[dict(id=i,kind="semantic",state="done") for i in ids])
                entries, chunks = [], []
                for i in ids:
                    vector = vectors[i%len(corpus)]
                    data = snapshot(db,i)
                    evidence = dict(kind="摘要",part=0,start=0,text=data["parts"][0]["text"])
                    entries.append(dict(item_id=i,job_id=i,fingerprint=data["fingerprint"],models=model,
                                    config="{}",vector=vector.astype("<f4").tobytes(),claims=json.dumps([evidence])))
                    chunks.append(dict(job_id=i,body_hash=data["body_hash"],vectors=vector.astype("<f2").tobytes()))
                db.execute(insert(Semantic),entries)
                db.execute(insert(ChunkIndex),chunks)
                db.commit()
            count = 0
            @event.listens_for(engine, "before_cursor_execute")
            def observe(*args):
                nonlocal count
                count += 1

            def measure(label, fn):
                nonlocal count
                count = 0
                with Session(engine) as db:
                    t = perf_counter()
                    n = fn(db)
                    print(label,n,"seconds",round(perf_counter()-t,3),"sql",count,flush=True)
            measure("full evidence revalidation",lambda db:sum(bool(current(db,row)) for row in db.scalars(select(Semantic))))
            for q in ("","自行车旅行","自行车旅行"):
                measure("search" if q else "browse",lambda db:search(Search(subject_id=1,query=q),db)["total"])
        finally:
            engine.dispose()


if __name__ == "__main__":
    run()
    # Separate CPU stress case, not a relevance experiment or real content.
    matrix = np.random.default_rng(7).standard_normal((10000,512),dtype="f4")
    matrix /= np.linalg.norm(matrix,axis=1,keepdims=True)
    items = [dict(id=i,platform="load",body_hash=str(i)) for i in range(len(matrix))]
    t = perf_counter()
    group(items, matrix)
    print("synthetic grouping 10000 seconds", round(perf_counter()-t,3))

