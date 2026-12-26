"""Filter by authorization before ranking. Only hydrate evidence for the requested page."""
import json
from collections import Counter, defaultdict, deque

import numpy as np
from fastapi import HTTPException
from sqlalchemy import select, and_, func, literal

from ..models import Account, ChunkIndex, RawItem, Revision, Semantic, Work, ReviewEvent
from ..permissions import expired
from ..worker import ACTIVE
from .ranking import blend, DUPLICATE, RELATED, windows

APPROXIMATE_FROM = 3000


def group(items, vectors):
    """Greedy leader assignment. Copies are always compared with their first original."""
    exact, roots, grouped = {}, {}, set()
    buckets = defaultdict(lambda: deque(maxlen=64))
    large = len(items) >= APPROXIMATE_FROM
    keys = None
    if large:
        mean = vectors.mean(0)
        keys = np.vstack([np.argpartition(batch - mean, -6, axis=1)[:, -6:].copy()
                          for batch in np.array_split(vectors, (len(items)+511)//512)])
    leaders = []
    pairs = []
    for j, item in enumerate(items):
        body = item["body_hash"]
        original = exact.setdefault(body, j) if body else j
        if original != j:
            i = original
            score = vectors[i] @ vectors[j]
        else:
            if large:
                candidates = sorted({i for k in keys[j] for i in buckets[k]})
            else:
                candidates = leaders
            if candidates:
                subset = np.asarray(candidates, dtype=int)
                scores = np.einsum("ij,j->i", vectors[subset], vectors[j])
                pos = int(scores.argmax())
                i, score = candidates[pos], scores[pos]
            if not candidates or score < RELATED:
                leaders.append(j)
                if large:
                    for k in keys[j]:
                        buckets[k].append(j)
                continue
        roots[j] = roots.get(i, i)
        grouped.add(roots[j])
        pairs.append(dict(left=items[i]["id"], right=item["id"], score=round(float(score), 4),
                          cross=items[i]["platform"] != item["platform"],
                          reason="同文" if original != j else "疑似重复" if score >= DUPLICATE else "语义相近"))
    return len(grouped), pairs


def read_vector(blob, dtype):
    if not blob or (dtype == '<f4' and len(blob) != 2048) or len(blob) % (512 * np.dtype(dtype).itemsize):
        raise HTTPException(409, "索引维度异常，请重建")
    matrix = np.frombuffer(blob, dtype=dtype).reshape(-1,512)
    if not np.isfinite(matrix).all():
        raise HTTPException(409, "向量损坏，请重建")
    return matrix


def ranked(db, body, query, target, compatible, current):
    # Stream packed windows only for a text query. SQL does not return full revisions.
    stmt = (select(RawItem.id, Account.platform, Revision.published_at, Revision.owner_id,
                   RawItem.expires_at, Work.state, Semantic.job_id, Semantic.models,
                   Semantic.expires_at, Semantic.review, Semantic.vector, Semantic.claims,
                   ChunkIndex.body_hash,
                   select(ReviewEvent.id).where(ReviewEvent.job_id == Semantic.job_id,
                                                ReviewEvent.claim_index.is_not(None)).exists(),
                   ChunkIndex.vectors if query else literal(None),
                   func.instr(func.lower(Revision.text), query.lower()) if query else literal(0))
            .select_from(RawItem).join(Account)
            .join(Revision, and_(Revision.item_id == RawItem.id, Revision.version == RawItem.version))
            .outerjoin(Semantic, Semantic.item_id == RawItem.id)
            .outerjoin(Work, Work.id == Semantic.job_id)
            .outerjoin(ChunkIndex, ChunkIndex.job_id == Semantic.job_id)
            .where(Account.subject_id == body.subject_id).order_by(RawItem.id))
    active = missing = failed = pending_chunks = 0
    items, vectors, topics = [], [], Counter()
    audit = dict(approved=0,rejected=0,pending=0,corrected=0)
    deadline = None
    for (key, platform, published, owner, expiry, state, job, models, limit, review,
         blob, claims, body_hash, corrected, packed, match) in db.execute(stmt.execution_options(yield_per=64)):
        active += int(state in ACTIVE)
        failed += int(state == "failed")
        if (not blob or not compatible(models) or owner != body.subject_id
                or expired(expiry) or expired(limit)):
            missing += int(state not in ACTIVE)
            continue
        if body.platform and platform != body.platform:
            continue
        stamp = published[:10]
        if (body.start and stamp < body.start) or (body.end and (not stamp or stamp > body.end)):
            continue
        if body_hash is None:
            # Pre-007 results remain readable until the user requests incremental backfill.
            old = current(db, db.get(Semantic, key))
            if not old:
                continue
            pending_chunks += 1
            body_hash = old["body_hash"]
        if limit and (not deadline or limit < deadline):
            deadline = limit
        audit[review] += 1
        audit['corrected'] += int(corrected)
        vector = read_vector(blob, "<f4")[0]
        item = dict(id=key, platform=platform, body_hash=body_hash, review=review)
        if review != "rejected":
            topics.update(c["text"] for c in json.loads(claims) if c["kind"] == "主题")
        if key == body.similar:
            target = vector
        if query:
            center = float(vector @ target)
            item["score"] = center
            if packed:
                chunks = read_vector(packed, "<f2").astype("f4")
                scores = np.einsum("ij,j->i", chunks, target)
                best = int(scores.argmax())
                item["hit"] = best
                item["score"] = float(blend(center, float(scores[best]), bool(match)))
        items.append(item)
        vectors.append(vector)
    if body.similar and target is None:
        raise HTTPException(404, "所选内容已失效或不在当前范围")
    eligible = [i for i,x in enumerate(items) if x["review"] != "rejected"]
    groups, pairs = group([items[i] for i in eligible], np.array([vectors[i] for i in eligible]))
    if body.similar:
        for x,v in zip(items,vectors):
            x["score"] = float(v @ target)
        items = [x for x in items if x["id"] != body.similar]
    if target is not None:
        items.sort(key=lambda x: -x["score"])
    start = (body.page-1)*12
    page = []
    for item in items[start:start+12]:
        data = current(db, db.get(Semantic, item["id"]))
        if not data:
            raise HTTPException(409, "来源已变化，请重新执行增量分析")
        if "score" in item:
            data["score"] = round(item["score"],4)
        if "hit" in item:
            rev = db.get(Revision, (data["id"], data["version"]))
            offset, snippet = list(windows(rev.text))[item["hit"]]
            data["hit"] = dict(text=snippet, offset=offset, kind="正文")
        page.append(data)
    if expired(deadline):
        raise HTTPException(409, "检索期间授权到期，请刷新")
    return dict(total=len(items), items=page, active=active, missing=missing, failed=failed,
                topics=topics.most_common(6), clusters=groups, pairs=pairs[:50], matches=len(pairs),
                expires_at=deadline, pending_chunks=pending_chunks, approximate=len(eligible)>=APPROXIMATE_FROM,
                duplicate_threshold=DUPLICATE, audit=audit)

