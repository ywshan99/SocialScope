"""Rebuild a bounded evidence set from current authorized records only."""
import hashlib
import json
import re
from itertools import zip_longest

from sqlalchemy import select
from ..ai.contracts import warning
from ..models import Account, Analysis, EvidenceRow, Media, MediaBlob, Output, RawItem, Revision, Work
from ..permissions import expired
from .ranking import windows, WIDTH


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def split(value, **source):
    for match in re.finditer(r"[^\n。！？!?]{1,160}[。！？!?]?", value):
        text = match[0].strip()
        if text:
            yield dict(source, text=text, offset=match.start() + match[0].index(text), warning=warning(text))


def snapshot(db, key, include_chunks=True, *, media_rows=None, chunk_indices=None):
    item = db.get(RawItem, key)
    if not item or expired(item.expires_at):
        return None
    account = db.get(Account, item.account_id)
    rev = db.get(Revision, (key, item.version))
    if not rev or rev.owner_id != account.subject_id:
        return None
    channels = {"标题": [], "正文": [], "图片": [], "关键帧": [], "语音": []}
    limits = [item.expires_at]
    truncated = False

    def append(kind, value, **ref):
        nonlocal truncated
        for part in split(value, kind=kind, **ref):
            if len(channels[kind]) >= 24:
                truncated = True
                break
            channels[kind].append(part)

    append("标题", rev.title, sha=rev.file_sha256)
    append("正文", rev.text, sha=rev.file_sha256)
    runs = media_rows
    if runs is None:
        runs = (select(Media, MediaBlob, Work, Analysis).join(MediaBlob, Media.blob_id == MediaBlob.id)
                .join(Work, Work.media_id == Media.id).join(Analysis, Analysis.job_id == Work.id)
                .where(Media.item_id == key, Media.account_id == account.id, Work.state == "done",
                       Analysis.subject_id == account.subject_id, Analysis.account_id == account.id,
                       Analysis.source_sha == MediaBlob.sha256).order_by(Work.id.desc()))
        runs = ((*row, None) for row in db.execute(runs))
    seen = set()
    for media, blob, job, run, rows in runs:
        if (media.item_id != key or media.account_id != account.id or run.account_id != account.id
                or run.subject_id != account.subject_id or run.source_sha != blob.sha256
                or job.media_id != media.id or job.id != run.job_id or job.state != "done"):
            return None
        pair = media.id, job.kind
        if pair in seen or expired(media.expires_at):
            continue
        seen.add(pair)
        limits.append(media.expires_at)
        image = blob.mime.startswith("image/")
        kind = "语音" if job.kind == "transcription" else "图片" if image else "关键帧"
        if rows is None:
            rows = db.execute(select(EvidenceRow, Output).outerjoin(Output, Output.id == EvidenceRow.output_id)
                              .where(EvidenceRow.job_id == run.job_id).order_by(EvidenceRow.id).limit(25))
        for ev, out in rows:
            if ev.job_id != job.id:
                return None
            if image:
                if ev.output_id or ev.input_sha != blob.sha256:
                    return None
            else:
                if not out or out.id != ev.output_id or out.media_id != media.id or out.sha256 != ev.input_sha or (
                        out.kind != ("audio" if kind == "语音" else "keyframe")):
                    return None
            append(kind, ev.text, media=media.id, run=job.id, evidence=ev.id,
                   sha=ev.input_sha, locator=json.loads(ev.locator))
    parts = [p for group in zip_longest(*channels.values()) for p in group if p]
    if not parts:
        return None
    data = dict(id=key, version=item.version, subject_id=account.subject_id, account_id=account.id,
                platform=account.platform, published=rev.published_at, parts=parts[:24],
                expires_at=min(filter(None, limits), default=None), truncated=truncated or len(parts)>24,
                body_hash=digest("".join(rev.text.split())) if rev.text.strip() else None)
    # Keep the original fingerprint and part indices stable across the 006 upgrade.
    data["fingerprint"] = digest(data)
    if include_chunks and len(rev.text) > WIDTH:
        for offset, value in windows(rev.text):
            if chunk_indices is not None:
                if len(data["parts"]) > max(chunk_indices, default=-1):
                    break
                if len(data["parts"]) not in chunk_indices:
                    # Keep original offsets into the part array without hydrating unrelated windows.
                    data["parts"].append(None)
                    continue
            data["parts"].append(dict(kind="正文", text=value, offset=offset,
                                      sha=rev.file_sha256, warning=warning(value)))
    return data

