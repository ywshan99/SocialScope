"""Extractive fusion. Only source offsets selected by the host may become claims."""
import json
import re
from functools import lru_cache
from importlib.metadata import distribution
from collections import Counter

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..ai.contracts import Settings, Strict
from ..ai.providers import settings
from ..models import ChunkIndex, Revision, Semantic
from .ranking import encode_chunks, WIDTH
from ..pipeline import ProcessingError
from ..permissions import expired
from .runtime import providers, unit, keywords
from .sources import snapshot


@lru_cache(maxsize=1)
def version():
    return "fusion-3 | " + " | ".join(s.revision for s in providers.items.values())


def compatible(value):
    return value in (version(), version().replace("fusion-3 |", "fusion-2 |", 1))


def enabled(db):
    return settings(db, "llm").enabled and all(s.ready() for s in providers.items.values())


@lru_cache(maxsize=1)
def dictionary():
    # Read only the packaged lexicon. No serialization or writable shared cache.
    with distribution("jieba").locate_file("jieba/dict.txt").open(encoding="utf8") as f:
        return {w for line in f for w, freq, tag in [line.split()]
                if len(w) >= 2 and tag.startswith(("n", "v", "a"))}


def candidates(lines):
    lexicon = dictionary()
    for line in lines:
        for token in re.findall(r"[a-zA-Z][\w-]*|[一-鿿]+", line, flags=re.ASCII):
            if token.isascii():
                if 2 <= len(token) <= 20:
                    yield token
                continue
            while token:
                word = next((token[:n] for n in range(min(len(token), 8), 1, -1)
                             if token[:n] in lexicon), "")
                if word:
                    yield word
                token = token[len(word) or 1:]


def verified_words(output, lines):
    if type(output) is not str or len(output)>256:
        return []
    return list(dict.fromkeys(w for w in re.split(r"[,，、；;\s]+", output)
                if re.fullmatch(r"[\w-]{2,20}", w) and any(w in s for s in lines)))[:5]


class Claim(Strict):
    kind: str
    part: int
    start: int
    text: str


def verify(claims, parts):
    if not isinstance(claims, list) or not 1 <= len(claims) <= 9:
        raise ProcessingError("结论数量异常")
    for obj in claims:
        c = Claim.model_validate(obj)
        if (c.kind not in ("摘要", "关键词", "主题") or not 0 <= c.part < len(parts)
                or not c.text or c.start < 0 or
                parts[c.part]["text"][c.start:c.start+len(c.text)] != c.text):
            raise ProcessingError("结论缺少对应原文")
    return claims


def validate(db, job_id):
    row = db.scalar(select(Semantic).where(Semantic.job_id == job_id))
    if not row or not enabled(db) or not compatible(row.models):
        raise ProcessingError("模型停用、缺失或版本已变化")
    data = snapshot(db, row.item_id)
    if not data or data["fingerprint"] != row.fingerprint:
        raise ProcessingError("内容、归属、证据或授权发生变化")
    return row, data


def execute(engine, job, check):
    with Session(engine) as db:
        row, data = validate(db, job.id)
        config = Settings.model_validate_json(row.config)
        body = db.get(Revision, (row.item_id, data["version"])).text
        backfill = bool(row.vector)
    return analyze(body, data['parts'], config, check, backfill)


def analyze(body, parts, config, check, backfill=False):
    check(10, "编码正文与关联证据")
    lines = [p["text"] for p in parts]
    embed = providers.items["embedding"].infer
    chunks = encode_chunks(body, embed, check)
    packed = chunks.astype("<f2").tobytes()
    if backfill:
        return packed, None
    n = len(lines) - len(chunks) if len(body) > WIDTH else len(lines)
    vectors = chunks if n == len(lines) == 1 and lines[0] == body else embed(lines[:n])
    if n < len(lines):
        vectors = np.concatenate([vectors, chunks])
    # Give each modality equal weight, irrespective of OCR box count.
    kinds = list(dict.fromkeys(p["kind"] for p in parts))
    center = unit(np.mean([unit(chunks.mean(0)) if k == "正文" else
                           unit(vectors[[i for i,p in enumerate(parts) if p["kind"] == k]].mean(0))
                           for k in kinds], axis=0))
    # Repeated complete sentences can dominate an extract. Keep all vectors for search,
    # but rank clean passages first when a non-repeated alternative exists.
    counts = Counter(s.strip() for s in re.split(r"[。！？!?\n]", body) if len(s.strip()) >= 8)
    repeated = {s for s, count in counts.items() if count >= 3}
    excluded = {i for i, line in enumerate(lines) if parts[i]["kind"] == "正文" and
                any(s.strip() in repeated for s in re.split(r"[。！？!?\n]", line))}
    clean = [i for i in range(len(lines)) if i not in excluded]
    focus = unit(vectors[clean].mean(0)) if clean and excluded else center
    order = sorted(range(len(lines)), key=lambda i: (
        i in excluded, i >= n and i in excluded, -float(vectors[i] @ focus)))
    selected = [next(i for i in order if parts[i]["kind"] == k) for k in kinds]
    check(45, "本地提取主题词")
    prompt = [lines[i] for i in selected]
    output, device = keywords(prompt, config)
    proposed = verified_words(output, prompt)
    check(85, "核对原文与关键词")
    pool = Counter(candidates(dict.fromkeys(lines[i] for i in (clean or order))))
    words = list(dict.fromkeys(proposed + [w for w,_ in pool.most_common(32)]))
    claims = []
    if words:
        scores = embed(words) @ focus
        ranking = sorted(range(len(words)), key=lambda i: -float(scores[i])-.08*(words[i] in proposed))
        for j, idx in enumerate(ranking[:4]):
            word = words[idx]
            i = next(i for i in order if word in lines[i])
            claims.append(dict(kind="关键词" if j else "主题", part=i, start=lines[i].index(word), text=word))
    # Prefer a representative sentence containing the ranked topic where possible.
    topic = claims[0]["text"] if claims else ""
    for k in kinds:
        indices = [i for i in order if parts[i]["kind"] == k]
        i = next((j for j in indices if j not in excluded and topic in lines[j]), indices[0])
        claims.append(dict(kind="摘要", part=i, start=0, text=lines[i]))
    return packed, (device, center.astype("<f4").tobytes(), verify(claims, parts))


def publish(db, job, result):
    row, data = validate(db, job.id)
    packed, analysis = result
    db.add(ChunkIndex(job_id=job.id, body_hash=data["body_hash"] or "", vectors=packed))
    if analysis is None:
        return
    device, vector, claims = analysis
    row.device, row.vector = device, vector
    row.claims = json.dumps(verify(claims, data["parts"]), ensure_ascii=False)


def current(db, row, *, revision_id=None, media_rows=None, references_only=False):
    from .reviews import revision
    if row and row.vector and compatible(row.models) and not expired(row.expires_at):
        claims = json.loads(row.claims)
        indices = {Claim.model_validate(c).part for c in claims} if references_only else None
        data = snapshot(db, row.item_id, media_rows=media_rows, chunk_indices=indices)
        if data and data["fingerprint"] == row.fingerprint:
            data.update(claims=verify(claims, data["parts"]), job_id=row.job_id,
                        revision=revision(db, row.job_id) if revision_id is None else revision_id, review=row.review, reviewed_at=row.reviewed_at, device=row.device, models=row.models)
            return data
