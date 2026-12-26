"""Single local worker. Each attempt owns a generation; stale attempts cannot publish."""
import hashlib
import logging
import time
from contextlib import contextmanager
from tempfile import TemporaryFile
from threading import Event, Thread

from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from .semantic import engine as fusion, runtime
from .models import Semantic
from .ai.execution import execute, check_owner
from .ai.providers import registry, settings
from .models import Analysis, EvidenceRow, now, Media, MediaBlob, Output, RawItem, Work
from .permissions import expired
from .pipeline import PIPELINES, ProcessingError

log = logging.getLogger("socialscope.worker")
ACTIVE = ("queued", "running", "paused")


class Interrupted(Exception):
    pass


def accessible(db, media):
    if not media or expired(media.expires_at):
        return False
    if media.item_id:
        item = db.get(RawItem, media.item_id)
        return bool(item and not expired(item.expires_at))
    return True


@contextmanager
def write(engine):
    with Session(engine, expire_on_commit=False) as db:
        db.execute(text("BEGIN IMMEDIATE"))
        yield db
        db.commit()


def verify(engine, model, key, check, target=None):
    with Session(engine) as db:
        row = db.get(model, key)
        if not row:
            raise ProcessingError("待检查的文件已被清理")
        expected, size = row.sha256, row.size
        mime = row.mime
    digest = hashlib.sha256()
    offset = 0
    while offset < size:
        check()
        with Session(engine) as db:
            conn = db.connection()
            conn.exec_driver_sql("BEGIN")
            query = select(Media).where(Media.blob_id == key) if model is MediaBlob else (
                select(Media).join(Output).where(Output.id == key))
            if not any(accessible(db, m) for m in db.scalars(query)):
                raise ProcessingError("检查期间文件被删除或授权已到期")
            if db.scalar(select(model.sha256).where(model.id==key)) != expected:
                raise ProcessingError("检查期间文件已变化，请重试")
            with conn.connection.driver_connection.blobopen(model.__tablename__, "data", key, readonly=True) as blob:
                if len(blob) != size:
                    return False, mime, expected
                blob.seek(offset)
                chunk = blob.read(1024*1024)
        digest.update(chunk)
        if target:
            target.write(chunk)
        offset += len(chunk)
    return offset > 0 and digest.hexdigest() == expected, mime, expected


def audit(engine, check):
    with Session(engine) as db:
        problems = int(db.execute(text("PRAGMA quick_check")).scalar() != "ok")
        problems += len(db.execute(text("PRAGMA foreign_key_check")).all())
        sources = db.scalars(select(MediaBlob.id)).all()
        results = db.scalars(select(Output.id)).all()
    bad, skipped = [], 0
    files = [(MediaBlob, k) for k in sources] + [(Output, k) for k in results]
    for n, (model, key) in enumerate(files):
        check(5+int(n*90/len(files)), "核对文件大小与 SHA-256")
        with Session(engine) as db:
            query = select(Media).where(Media.blob_id == key) if model is MediaBlob else (
                select(Media).join(Output).where(Output.id == key))
            if not any(accessible(db, m) for m in db.scalars(query)):
                skipped += 1
                continue
        if not verify(engine, model, key, check)[0]:
            bad.append(("原件" if model is MediaBlob else "产物")+f" #{key}")
    if problems or bad:
        raise ProcessingError(f"数据库异常 {problems} 项，文件异常 {len(bad)} 项 " + "、".join(bad[:8]))
    return f"数据库检查通过，文件通过 {len(files)-skipped} 项，跳过 {skipped} 项"


class Worker:
    def __init__(self, engine):
        self.engine = engine
        self.last_cleanup = 0
        self.stop = Event()
        self.thread = Thread(target=self.loop, daemon=True, name="media-queue")

    def start(self):
        with write(self.engine) as db:
            db.execute(update(Work).where(Work.state=="running").values(
                state="queued", progress=0, message="服务重新启动，等待重做"))
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=8)
        if not self.thread.is_alive():
            runtime.release(True)

    def loop(self):
        while not self.stop.is_set():
            try:
                if self.step():
                    continue
            except Exception as exc:
                log.error("queue %s", type(exc).__name__)
            self.stop.wait(.5)

    def step(self):
        runtime.release()
        if time.monotonic() - self.last_cleanup > 30:
            with write(self.engine) as db:
                db.execute(delete(Semantic).where(Semantic.expires_at <= now()))
            self.last_cleanup = time.monotonic()
        with Session(self.engine) as reader:
            if not reader.scalar(select(Work.id).where(Work.state=="queued").limit(1)):
                return False
        with write(self.engine) as db:
            job = db.scalar(select(Work).where(Work.state=="queued").order_by(Work.id).limit(1))
            if not job:
                return False
            job.state = "running"
            job.attempt += 1
            job.progress, job.message = 1, "准备中"
        last = 0
        last_message = None

        def current(db):
            row = db.get(Work, job.id)
            if not row or row.state!="running" or row.attempt!=job.attempt or self.stop.is_set():
                raise Interrupted()
            return row

        def authorize(db):
            if job.media_id and not accessible(db, db.get(Media, job.media_id)):
                raise ProcessingError("授权已到期或媒体已删除")

        def check(progress=None, message=""):
            nonlocal last, last_message
            if (not message or message==last_message) and time.monotonic()-last < .18 and not self.stop.is_set():
                return
            last = time.monotonic()
            with write(self.engine) as db:
                row = current(db)
                authorize(db)
                if progress is not None:
                    last_message = message
                    row.progress, row.message = progress, message

        try:
            outputs = []
            if job.kind == "semantic":
                result = fusion.execute(self.engine, job, check)
                message = "已更新语义索引与证据"
            elif job.kind in registry.items:
                runtime.release(True)
                device, evidence = execute(self.engine, job, check)
                message = f"提取 {len(evidence)} 条证据"
            elif job.kind == "audit":
                message = audit(self.engine, check)
            else:
                with Session(self.engine) as db:
                    authorize(db)
                    key = db.get(Media, job.media_id).blob_id
                with TemporaryFile() as source:
                    check(4, "校验原始文件")
                    ok, mime, digest = verify(self.engine, MediaBlob, key, check, source)
                    if not ok:
                        raise ProcessingError("原始文件大小或摘要不匹配")
                    source.seek(0)
                    outputs = PIPELINES[job.kind].run(source, mime, digest, check)
                message = f"已生成 {len(outputs)} 份处理结果"
            with write(self.engine) as db:
                row = current(db)
                authorize(db)
                if job.kind == "semantic":
                    fusion.publish(db, job, result)
                elif job.kind in registry.items:
                    run = db.get(Analysis,job.id)
                    check_owner(db,db.get(Media,job.media_id),run)
                    if not settings(db,job.kind).enabled:
                        raise ProcessingError("模型已停用")
                    run.device,run.completed_at = device,now()
                    db.add_all(evidence)
                if outputs:
                    previous = db.scalars(select(Output).where(Output.media_id==job.media_id)).all()
                    by_key = {(o.kind,o.ordinal):o for o in previous}
                    additions = []
                    for output in outputs:
                        old = by_key.get((output.kind,output.ordinal))
                        if old and old.sha256==output.sha256 and old.timestamp_ms==output.timestamp_ms:
                            by_key.pop((output.kind,output.ordinal))
                        else:
                            output.media_id = job.media_id
                            additions.append(output)
                    for old in by_key.values():
                        if db.scalar(select(EvidenceRow.id).where(EvidenceRow.output_id==old.id)):
                            raise ProcessingError("输入已被引用，请先清理对应分析记录")
                        db.delete(old)
                    db.flush()
                    db.add_all(additions)
                row.state, row.progress, row.message = "done", 100, message
        except Interrupted:
            pass
        except Exception as exc:
            log.warning("job=%s error=%s", job.id, type(exc).__name__)
            with write(self.engine) as db:
                row = db.get(Work, job.id)
                if row and row.state=="running" and row.attempt==job.attempt:
                    row.state = "failed"
                    row.message = str(exc) if isinstance(exc, ProcessingError) else "处理失败，请检查文件、编码与剩余空间"
        return True



