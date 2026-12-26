"""Offline suggestions only. Never writes aliases or accepts free-form prompts."""
from collections import Counter
from threading import BoundedSemaphore

import numpy as np
from fastapi import HTTPException

from ..pipeline import ProcessingError
from ..ai.providers import settings
from ..semantic.runtime import providers

LIMIT = 128
FOCUS_SIZE = 512
slot = BoundedSemaphore(1)


def similarity(names):
    model = providers.items["embedding"]
    matrix = np.concatenate([model.infer(names[i:i+16]) for i in range(0,len(names),16)])
    return np.clip(matrix @ matrix.T, -1, 1)


def against(word, others):
    """One-to-many comparison without constructing a quadratic similarity matrix."""
    model = providers.items["embedding"]
    anchor = model.infer([word])[0]
    for i in range(0, len(others), 16):
        vectors = model.infer(others[i:i+16])
        yield from np.clip(vectors @ anchor, -1, 1)


def candidates(report, focus_job=None, page=1):
    sources = {a["original"]["name"] for a in report["aliases"]}
    targets = {a["canonical"]["name"] for a in report["aliases"]}
    frequency = Counter()
    refs = {}
    for block in (report,report.get("previous")):
        if not block:
            continue
        for row in block["records"]:
            word = row["raw_topic"]
            if word and word not in sources:
                frequency[word] += 1
                refs.setdefault(word,row["job_id"])
    ordered = sorted(frequency,key=lambda w:(-frequency[w], w))
    words = ordered[:LIMIT]
    pairs = []
    pages = 1
    total = len(ordered)
    if focus_job is not None:
        focus = next((name for name,job in refs.items() if job == focus_job), None)
        if focus is None or focus in targets:
            raise HTTPException(409, "请选择当前报告中尚未归并的主题原词")
        others = [word for word in ordered if word != focus]
        total = len(others)
        pages = max(1,(total+FOCUS_SIZE-1)//FOCUS_SIZE)
        if page > pages:
            raise HTTPException(422, "比较页码超出范围")
        words = others[(page-1)*FOCUS_SIZE:page*FOCUS_SIZE]
        if words:
            for word, score in zip(words, against(focus, words), strict=True):
                pairs.append(dict(source=focus_job, target=refs[word], score=round(float(score),5),
                                  source_count=frequency[focus],target_count=frequency[word]))
    elif page != 1:
        raise HTTPException(422, "仅指定原词时支持翻页")
    elif len(words)>1:
        scores = similarity(words)
        for i, left in enumerate(words):
            for j in range(i+1,len(words)):
                right = words[j]
                if left in targets and right in targets:
                    continue
                # Prefer an existing canonical topic, then the more frequent label.
                a,b = (left,right) if right in targets else (right,left)
                pairs.append(dict(source=refs[a],target=refs[b],score=round(float(scores[i,j]),5),
                                  source_count=frequency[a],target_count=frequency[b]))
    pairs.sort(key=lambda p:-p["score"])
    return dict(total=total, compared=len(words), pairs=pairs[:12],
                page=page, pages=pages, focus_job=focus_job,
                model=providers.items["embedding"].revision)


def available(db):
    if not settings(db,"llm").enabled or not providers.items["embedding"].ready():
        raise HTTPException(409, "语义分析未启用或缺少本地向量模型")


def suggest(db, body, build):
    if not slot.acquire(blocking=False):
        raise HTTPException(429, "正在生成归并候选，请稍后重试")
    try:
        report = build(db,body.scope)
        if report["token"] != body.token:
            raise HTTPException(409, "报告已变化，请刷新")
        available(db)
        db.rollback()
        try:
            if getattr(body,"focus_job",None) is None and getattr(body,"page",1) == 1:
                result = candidates(report)
            else:
                result = candidates(report,body.focus_job,body.page)
        except (ProcessingError, RuntimeError, ValueError, OSError):
            raise HTTPException(503, "本地向量计算失败，请检查模型和内存") from None
        del report
        # Recheck both the scope and review states after potentially slow inference.
        if build(db,body.scope)["token"] != body.token:
            raise HTTPException(409, "推理期间报告已变化，请刷新")
        available(db)
        return result
    finally:
        slot.release()
