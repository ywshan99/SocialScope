"""Only inspect the supplied bytes. No external filenames, URLs or playlists."""

from pathlib import Path

import av
from fastapi import HTTPException
from PIL import Image
from sqlalchemy import func, select, text

from .models import Media, MediaBlob, RawItem, Account
from .permissions import expired

LIMIT = 128 * 1024 * 1024
IMAGES = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "webp": "WEBP"}
STREAMS = {
    "mp4": ("mov", "video/mp4", {"h264"}),
    "webm": ("matroska", "video/webm", {"vp8", "vp9", "av1"}),
    "mp3": ("mp3", "audio/mpeg", {"mp3", "mp3float"}),
    "wav": ("wav", "audio/wav", {"pcm_s16le", "pcm_u8", "pcm_s24le", "pcm_s32le"}),
    "ogg": ("ogg", "audio/ogg", {"vorbis", "opus"}),
    "m4a": ("mov", "audio/mp4", {"aac"}),
}


def inspect_file(file, name):
    ext = Path(name).suffix.lower()[1:]
    file.seek(0)
    try:
        if ext in IMAGES:
            with Image.open(file, formats=[IMAGES[ext]]) as image:
                if image.width * image.height > 32_000_000 or getattr(image, "is_animated", False):
                    raise ValueError()
                image.load()
                return "image/" + image.format.lower()
        if ext in STREAMS:
            fmt, mime, codecs = STREAMS[ext]
            with av.open(file, format=fmt, options={"protocol_whitelist": "pipe"}) as container:
                streams = container.streams.video if mime.startswith("video") else container.streams.audio
                if not streams or streams[0].codec_context.name not in codecs:
                    raise ValueError()
                if mime.startswith("audio") and any(not s.disposition.attached_pic & s.disposition
                                                   for s in container.streams.video):
                    raise ValueError()
                if mime.startswith("video") and streams[0].width * streams[0].height > 16_777_216:
                    raise ValueError()
                if not any(packet.size for packet in container.demux(streams[0])):
                    raise ValueError()
                return mime
    except (ValueError, OSError, EOFError, SyntaxError, av.error.FFmpegError, Image.DecompressionBombError):
        pass
    raise HTTPException(422, "文件损坏、扩展名不符或媒体编码不受支持")


def scope(db, account_id, item_id):
    account = db.get(Account, account_id)
    if not account:
        raise HTTPException(404, "账号不存在")
    if item_id:
        item = db.get(RawItem, item_id)
        if not item or item.account_id != account_id:
            raise HTTPException(422, "内容与所选账号不匹配")
        if expired(item.expires_at):
            raise HTTPException(403, "关联内容授权已到期")
    return account


def store(db, file, size, digest, task, basis, until):
    mime = inspect_file(file, task.filename)
    db.execute(text("BEGIN IMMEDIATE"))
    account = scope(db, task.account_id, task.item_id)
    if expired(until):
        raise HTTPException(422, "请选择未来的授权到期时间")
    blob = db.scalar(select(MediaBlob).where(MediaBlob.sha256 == digest))
    reused = blob is not None
    if not blob:
        blob = MediaBlob(sha256=digest, size=size, mime=mime, data=func.zeroblob(size))
        db.add(blob)
        db.flush()
        connection = db.connection().connection.driver_connection
        file.seek(0)
        with connection.blobopen("media_blobs", "data", blob.id) as target:
            while chunk := file.read(1024 * 1024):
                target.write(chunk)
    media = db.scalar(select(Media).where(Media.account_id == account.id,
                      Media.item_id == task.item_id, Media.blob_id == blob.id))
    if media:
        task.status = "duplicate"
        task.message = "重复关联，保留原授权"
    else:
        media = Media(account_id=account.id, item_id=task.item_id, blob_id=blob.id,
                      origin_handle=account.handle, origin_platform=account.platform,
                      filename=task.filename, authorization=basis, expires_at=until)
        db.add(media)
        db.flush()
        task.status = "reused" if reused else "added"
        task.message = "已复用存储" if reused else "导入成功"
    task.media_id = media.id
    result = {"id": media.id, "status": task.status, "message": task.message}
    db.add(task)
    db.commit()
    return result


