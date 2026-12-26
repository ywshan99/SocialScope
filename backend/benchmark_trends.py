"""Reproducible temporary-only trend load test, using synthetic reviewed fixtures."""
from datetime import datetime, timedelta, timezone
import json
import argparse
from contextlib import closing
import tracemalloc
from pathlib import Path
import tempfile
from time import perf_counter

from sqlalchemy import event, insert
from sqlalchemy.orm import Session
from app.db import Base, make_engine
from app.models import Account, Subject, RawItem, Revision, Semantic, Work
from app.models import Media, MediaBlob, Analysis, EvidenceRow, Output
from app.semantic.engine import version
from app.semantic.sources import snapshot
from app.semantic.runtime import embed, ready, BGE
from app.trends.routes import Scope, build
from evaluate_semantic import CASES, DISTRACTORS


def media_samples(db, size, step, frames=0):
    ids = range(1,size+1,step)
    db.execute(insert(MediaBlob),[dict(id=1,sha256="sample",size=1,mime="video/mp4" if frames else "image/png",data=b"x")])
    db.execute(insert(Media),[dict(id=i,account_id=i%3+1,item_id=i,blob_id=1,filename="demo.mp4" if frames else "demo.png",
        authorization="own",origin_platform=str(i%3+1),origin_handle="test") for i in ids])
    db.execute(insert(Work),[dict(id=i+size,media_id=i,kind="ocr",state="done") for i in ids])
    db.execute(insert(Analysis),[dict(job_id=i+size,account_id=i%3+1,subject_id=1,model="fixture",
        version="test",config="{}",source_sha="sample") for i in ids])
    if frames:
        for frame in range(frames):
            sha = f"synthetic-{frame}"
            db.execute(insert(Output),[dict(id=i+frame*size,media_id=i,kind="keyframe",ordinal=frame,
                  timestamp_ms=frame*1000,mime="image/png",size=1,sha256=sha,data=b"x") for i in ids])
            db.execute(insert(EvidenceRow),[dict(job_id=i+size,output_id=i+frame*size,input_sha=sha,
                  text=f"离线模拟画面第{frame}秒",locator=json.dumps({"frame_ms":frame*1000}),warning=False) for i in ids])
        return
    db.execute(insert(EvidenceRow),[dict(job_id=i+size,input_sha="sample",text="样例图片文字",
        locator="{}",warning=False) for i in ids])


def run(size=5000, media_step=0, unique=False, memory=False, frames=0, chars=0):
    assert ready(BGE)
    corpus = [s for _,s in CASES] + DISTRACTORS
    vectors = embed(corpus)
    if chars:
        corpus = [(s*((chars+len(s)-1)//len(s)))[:chars] for s in corpus]
    with tempfile.TemporaryDirectory() as root:
        engine = make_engine(Path(root)/"synthetic.db")
        try:
            Base.metadata.create_all(engine)
            with Session(engine) as db:
                db.add(Subject(id=1,name="压测样例",note=""))
                db.flush()
                db.add_all([Account(id=i,subject_id=1,platform=str(i),handle="test",nickname="") for i in (1,2,3)])
                db.flush()
                ids = range(1,size+1)
                stamp = datetime(2025,1,1,tzinfo=timezone.utc)
                db.execute(insert(RawItem),[dict(id=i,external_id=str(i),account_id=i%3+1,version=1) for i in ids])
                db.execute(insert(Revision),[dict(item_id=i,version=1,text=(f"主题{i:06d} " if unique else "")+corpus[i%len(corpus)],title="",
                    source_url="",published_at=(stamp+timedelta(hours=i)).isoformat(),modified_at="",
                    filename="test.json",file_sha256="sample",position=i,authorization="own",
                    platform=str(i%3+1),handle="test",owner_name="压测样例",owner_id=1) for i in ids])
                db.execute(insert(Work),[dict(id=i,kind="semantic",state="done") for i in ids])
                if media_step:
                    media_samples(db,size,media_step,frames)
                entries = []
                for i in ids:
                    data = snapshot(db,i)
                    part = len(data["parts"])-1 if chars and not unique else 0
                    topic = dict(kind="主题",part=part,start=0,text=data["parts"][part]["text"][:8 if unique else 3])
                    entries.append(dict(item_id=i,job_id=i,fingerprint=data["fingerprint"],models=version(),
                                    review="approved",config="{}",vector=vectors[i%len(corpus)].astype("<f4").tobytes(),
                                    claims=json.dumps([topic])))
                db.execute(insert(Semantic),entries)
                db.commit()
            count = 0
            @event.listens_for(engine,"before_cursor_execute")
            def observe(*args):
                nonlocal count
                count += 1
            for _ in range(2):
                with Session(engine) as db:
                    count = 0
                    start = perf_counter()
                    report = build(db, Scope(subject_id=1))
                    assert report["stats"]["count"] == size == sum(report["counts"])
                    print("items",size,"seconds",round(perf_counter()-start,3),"sql",count,flush=True)
            if unique:
                assert len(report["topics"]) == size
            if memory:
                from fastapi.testclient import TestClient
                from app.main import app
                from app.db import session
                def local():
                    with Session(engine) as db:
                        yield db
                original = app.state.engine
                app.state.engine = engine
                app.dependency_overrides[session] = local
                try:
                    with closing(TestClient(app)) as client:
                        start = perf_counter()
                        result = client.post("/api/trends/report?compact=true",json={"subject_id":1})
                        result.raise_for_status()
                        print("API seconds",round(perf_counter()-start,3),"bytes",len(result.content),flush=True)
                        assert result.json()["stats"]["count"] == size
                finally:
                    app.dependency_overrides.pop(session)
                    app.state.engine = original
                from app.trends.report import stream
                with Session(engine) as db:
                    streamed = build(db, Scope(subject_id=1),mode="stream")
                assert streamed["token"] == report["token"] == result.json()["token"]
                for fmt in ("txt","json"):
                    start = perf_counter()
                    length = sum(len(part) for part in stream(streamed,fmt))
                    print(fmt,"stream seconds",round(perf_counter()-start,3),"bytes",length,flush=True)
                del report, streamed, result
                for mode in ("full","compact","stream"):
                    tracemalloc.start()
                    with Session(engine) as db:
                        build(db, Scope(subject_id=1), mode=mode)
                    print(mode,"peak Python MiB",round(tracemalloc.get_traced_memory()[1]/1048576,2),flush=True)
                    tracemalloc.stop()
        finally:
            engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--size",type=int,default=5000)
    parser.add_argument("--media-step",type=int,default=0)
    parser.add_argument("--unique",action="store_true")
    parser.add_argument("--memory",action="store_true")
    parser.add_argument("--frames",type=int,default=0)
    parser.add_argument("--chars",type=int,default=0)
    args = parser.parse_args()
    if not 0<=args.frames<=100 or args.frames and not args.media_step:
        parser.error("frames 0..100 requires media-step > 0")
    if not 0<=args.chars<=99990 or args.chars * args.size > 50000000:
        parser.error("limit synthetic long text to 50 million characters")
    if args.frames and args.frames*((args.size+args.media_step-1)//args.media_step)>200000:
        parser.error("limit to 200000 synthetic frame rows")
    if not 1 <= args.size <= 100000 or args.media_step < 0:
        parser.error("size 1..100000, media-step >= 0")
    run(**vars(args))
