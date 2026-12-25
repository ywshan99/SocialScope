"""Evidence routing only. No model is loaded and no content leaves the database."""
from dataclasses import dataclass
from typing import Literal

from .models import MediaBlob, Output


@dataclass(frozen=True)
class Evidence:
    kind: str
    file_id: int
    sha256: str
    timestamp_ms: int | None = None


@dataclass(frozen=True)
class Plan:
    provider: str
    inputs: list[Evidence]
    missing: list[str]
    output: Literal["regions", "segments", "claims"]


def plan_inputs(source: MediaBlob, outputs: list[Output]):
    original = Evidence("source", source.id, source.sha256)
    refs = [Evidence(o.kind, o.id, o.sha256, o.timestamp_ms) for o in outputs]
    frames = [ref for ref in refs if ref.kind=="keyframe"]
    audio = [ref for ref in refs if ref.kind=="audio"]
    meta = [ref for ref in refs if ref.kind=="metadata"]
    kind = source.mime.split("/")[0]
    plans = {}
    if kind in ("image", "video"):
        images = [original] if kind=="image" else frames
        plans["ocr"] = Plan("OCRProvider", images, [] if images else ["keyframe"], "regions")
    if kind in ("audio","video"):
        plans["transcription"] = Plan("TranscriptionProvider", audio, [] if audio else ["audio"], "segments")
    plans["multimodal"] = Plan("MultimodalProvider", [original, *meta, *frames, *audio],
                               [] if meta else ["metadata"], "claims")
    return plans

