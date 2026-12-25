"""Local, deterministic preprocessing. No model or network calls."""
import hashlib
import io
import json
import wave
from dataclasses import dataclass
from typing import Callable

import av
from PIL import Image, ImageOps

from .media_store import STREAMS
from .models import Output


class ProcessingError(Exception):
    """Only fixed, user-safe messages may be raised here."""


@dataclass(frozen=True)
class Pipeline:
    accepts: tuple[str, ...]
    required: tuple[str, ...]
    run: Callable | None = None


def artifact(kind, data, mime, ordinal=0, timestamp=None):
    return Output(kind=kind, ordinal=ordinal, timestamp_ms=timestamp, data=data,
                  size=len(data), sha256=hashlib.sha256(data).hexdigest(), mime=mime)


def jpeg(image, kind, width, ordinal=0, timestamp=None):
    preview = image.copy()
    preview.thumbnail((width, width), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    preview.convert("RGB").save(buf, "JPEG", quality=86)
    return artifact(kind, buf.getvalue(), "image/jpeg", ordinal, timestamp)


def audio_track(container, stream, check, start):
    buf = io.BytesIO()
    converter = av.AudioResampler(format="s16", layout="mono", rate=16000)
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        for frame in container.decode(stream):
            fraction = (frame.time or 0) * av.time_base / (container.duration or av.time_base)
            check(start + int(max(0, min(1, fraction)) * (95-start)), "分离音轨")
            for sample in converter.resample(frame):
                wav.writeframesraw(bytes(sample.planes[0])[:sample.samples*2])
            if buf.tell() > 128 * 1024 * 1024:
                raise ProcessingError("分离音轨超过 128 MiB，请先分段")
        for sample in converter.resample(None):
            wav.writeframesraw(bytes(sample.planes[0])[:sample.samples*2])
        if not wav.getnframes():
            raise ProcessingError("未读到有效音频帧")
    return artifact("audio", buf.getvalue(), "audio/wav")


def process(source, mime, digest, check):
    outputs = []
    meta = {"mime": mime, "sha256": digest}
    check(10, "提取元数据")
    if mime.startswith("image/"):
        with Image.open(source, formats=["JPEG", "PNG", "WEBP"]) as image:
            image = ImageOps.exif_transpose(image)
            meta.update(width=image.width, height=image.height, mode=image.mode)
            check(60, "生成缩略图")
            outputs.append(jpeg(image, "thumbnail", 420))
    else:
        fmt = next(v[0] for v in STREAMS.values() if v[1] == mime)

        def open_source():
            source.seek(0)
            return av.open(source, format=fmt, options={"protocol_whitelist": "pipe"})

        with open_source() as container:
            if container.duration is not None:
                meta["duration_ms"] = round(container.duration * 1000 / av.time_base)
            has_audio = bool(container.streams.audio)
            if has_audio:
                audio = container.streams.audio[0].codec_context
                meta.update(audio_codec=audio.name, sample_rate=audio.sample_rate, channels=audio.channels)
            if mime.startswith("video/"):
                video = container.streams.video[0]
                meta.update(width=video.width, height=video.height, video_codec=video.codec_context.name,
                            fps=round(float(video.average_rate or 0), 3))
                video.codec_context.skip_frame = "NONKEY"
                count = 0
                for packet in container.demux(video):
                    check(15+count*3, "提取视频关键帧")
                    for frame in packet.decode():
                        if not frame.key_frame:
                            continue
                        if frame.width * frame.height > 16_777_216:
                            raise ProcessingError("视频帧尺寸超出限制")
                        stamp = round(frame.time * 1000) if frame.time is not None else None
                        image = frame.to_image()
                        if not count:
                            outputs.extend([jpeg(image, "cover", 1280, timestamp=stamp),
                                            jpeg(image, "thumbnail", 420, timestamp=stamp)])
                        count += 1
                        outputs.append(jpeg(image, "keyframe", 720, count, stamp))
                        if count == 12:
                            break
                    if count == 12:
                        break
                if not count:
                    raise ProcessingError("没有可解码的视频关键帧")
                meta["keyframes"] = count
        if has_audio:
            with open_source() as container:
                outputs.append(audio_track(container, container.streams.audio[0], check,
                                           55 if mime.startswith("video/") else 15))
    outputs.append(artifact("metadata", json.dumps(meta).encode(), "application/json"))
    return outputs


# Reserved stages cannot be scheduled until a reviewed provider is bound.
PIPELINES = {
    "prepare": Pipeline(("image", "video", "audio"), ("source",), process),
    "ocr": Pipeline(("image", "video"), ("source_or_keyframe",)),
    "transcription": Pipeline(("audio", "video"), ("audio",)),
    "multimodal": Pipeline(("image", "video", "audio"), ("metadata", "source")),
}

