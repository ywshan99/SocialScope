"""The host binds evidence to verified sources and validates provider output."""
import hashlib
import io
import json
import wave

from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Account, Media, MediaBlob, Analysis, EvidenceRow, Output
from ..pipeline import ProcessingError
from .contracts import Box, Span, Settings, warning
from .providers import registry, schedule, settings


def inputs(db, media, kind):
    blob = db.get(MediaBlob,media.blob_id)
    if kind=="ocr" and blob.mime.startswith("image/"):
        return [blob]
    target = "keyframe" if kind=="ocr" else "audio"
    return db.scalars(select(Output).where(Output.media_id==media.id,
                      Output.kind==target).order_by(Output.ordinal)).all()


def check_owner(db, media, run):
    if (media.account_id!=run.account_id or db.get(Account,media.account_id).subject_id!=run.subject_id
            or db.get(MediaBlob,media.blob_id).sha256!=run.source_sha):
        raise ProcessingError("媒体归属或原始文件已变化，请重新分析")


def validate(kind, raw, data, stamp):
    if not isinstance(raw,list) or len(raw)>5000:
        raise ProcessingError("输出记录数或结构异常")
    if kind=="ocr":
        with Image.open(io.BytesIO(data)) as image:
            w,h = ImageOps.exif_transpose(image).size
    else:
        with wave.open(io.BytesIO(data)) as wav:
            if (wav.getnchannels(),wav.getframerate(),wav.getsampwidth())!=(1,16000,2):
                raise ProcessingError("需要预处理的标准音轨")
            duration = wav.getnframes()//16
    for record in raw:
        if kind=="ocr":
            item = Box.model_validate(record)
            if item.x+item.width>w or item.y+item.height>h:
                raise ProcessingError("OCR 坐标越界")
            loc = dict(item.model_dump(exclude={"text"}),image_width=w,image_height=h,frame_ms=stamp)
        else:
            item = Span.model_validate(record)
            if item.end_ms>duration:
                raise ProcessingError("语音时间戳越界")
            loc = item.model_dump(exclude={"text"})
        yield item.text,loc


def execute(engine, job, check):
    spec = registry.items[job.kind]
    with Session(engine) as db:
        media = db.get(Media,job.media_id)
        run = db.get(Analysis,job.id)
        check_owner(db,media,run)
        config = Settings.model_validate_json(run.config)
        if not settings(db,job.kind).enabled or run.version!=spec.revision or not spec.ready():
            raise ProcessingError("模型未启用、版本已变化或权重缺失")
        refs = [(type(r),r.id,r.sha256) for r in inputs(db,media,job.kind)]
    if not refs:
        raise ProcessingError("缺少输入，请先完成预处理")
    check(5,"分配计算资源")
    device = schedule(spec,config)
    evidence = []
    for i,(model,key,digest) in enumerate(refs):
        check(10+int(80*i/len(refs)),f"识别第 {i+1} / {len(refs)} 份输入")
        with Session(engine) as db:
            row = db.get(model,key)
            if not row or (model is Output and row.media_id!=job.media_id):
                raise ProcessingError("证据来源已变化")
            data = row.data
            stamp = getattr(row,"timestamp_ms",None)
        if hashlib.sha256(data).hexdigest()!=digest:
            raise ProcessingError("输入文件摘要不匹配")
        try:
            raw = spec.infer(data, config, device, check)
        except RuntimeError as exc:
            import torch
            if config.device!="auto" or device!="cuda" or not isinstance(exc, torch.cuda.OutOfMemoryError):
                raise
            device="cpu"
            check(12,"显存不足，切换 CPU")
            raw = spec.infer(data, config, device, check)
        for text,loc in validate(job.kind,raw,data,stamp):
            evidence.append(EvidenceRow(job_id=job.id,output_id=key if model is Output else None,
                input_sha=digest,text=text,locator=json.dumps(loc),warning=warning(text)))
        if len(evidence)>5000:
            raise ProcessingError("证据条数超限")
    return device,evidence


