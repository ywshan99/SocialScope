"""Offline paired judgments. No working database access and no raw text in output."""
import argparse
import json
from pathlib import Path
import numpy as np
from pydantic import Field
from typing import Literal

from app.ai.contracts import Strict
from app.semantic.runtime import providers
from app.semantic.sources import digest
from app.trends.suggestions import similarity


class Judgment(Strict):
    kind: Literal["topic","copy"]
    left: str = Field(min_length=1,max_length=4096)
    right: str = Field(min_length=1,max_length=4096)
    label: bool
    second: bool | None = None


FIXTURES = {
    "topic": [
        ("自行车骑行","骑自行车"),("照相机","相机"),("西红柿","番茄"),("跑步训练","跑步锻炼"),
        ("宠物猫","家猫"),("露营装备","野营装备"),("咖啡制作","制作咖啡"),("航拍","航空摄影"),
        ("骑行","徒步"),("日出摄影","日落摄影"),("地铁","高铁"),("咖啡","咖啡机"),
        ("猫","狗"),("游泳","游泳池"),("野营装备","登山装备"),("苹果手机","苹果水果")],
    "copy": [
        ("湖边骑行。","湖边 骑行。"),("今天读书"," 今天读书"),("看日出！","看日出！"),("轻装出发","轻装\n出发"),
        ("天气很好。","天气很好！"),("明天开放","明天暂停开放"),("看日出","看日落"),("室外活动","活动室外")]
}


def load(path):
    if not path:
        return [Judgment(kind=k,left=a,right=b,label=i<len(rows)//2)
                for k,rows in FIXTURES.items() for i,(a,b) in enumerate(rows)]
    if not path.is_file() or path.stat().st_size>8_000_000:
        raise ValueError
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        row = Judgment.model_validate_json(line)
        if (not row.left.strip() or not row.right.strip() or len(rows)>=10000 or
                row.kind=="topic" and max(len(row.left),len(row.right))>193):
            raise ValueError
        rows.append(row)
    if not rows:
        raise ValueError
    return rows


def metrics(labels, predictions):
    tp = sum(a and b for a,b in zip(labels,predictions))
    n, positives = sum(predictions),sum(labels)
    return dict(n=len(labels),tp=tp,fp=n-tp,fn=positives-tp,
                precision=round(tp/n,4) if n else None,recall=round(tp/positives,4) if positives else None)


def agreement(rows):
    pairs = [(r.label,r.second) for r in rows if r.second is not None]
    if not pairs:
        return None
    n = len(pairs)
    observed = sum(a==b for a,b in pairs)/n
    a,b = [sum(values)/n for values in zip(*pairs)]
    expected = a*b+(1-a)*(1-b)
    return dict(n=n,agreement=round(observed,4),
                kappa=round((observed-expected)/(1-expected),4) if expected<1 else None)


def evaluate(rows):
    result = {}
    for kind in ("topic","copy"):
        samples = [r for r in rows if r.kind==kind]
        if not samples:
            continue
        labels = [r.label for r in samples]
        if kind=="topic":
            model = providers.items["embedding"]
            if not model.ready():
                raise SystemExit("缺少本地 BGE 权重")
            scores = []
            for start in range(0,len(samples),32):
                batch = samples[start:start+32]
                matrix = similarity([r.left for r in batch]+[r.right for r in batch])
                scores.extend(round(float(s),5) for s in np.diag(matrix[:len(batch),len(batch):]))
            result[kind] = {str(t):metrics(labels,[v>=t for v in scores]) for t in (.65,.75,.85)}
            result[kind]["model"] = model.revision
        else:
            def key(s):
                return digest("".join(s.split()))
            result[kind] = metrics(labels,[key(r.left)==key(r.right) for r in samples])
        result[kind]["reviewers"] = agreement(samples)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--authorized-jsonl",type=Path)
    path = parser.parse_args().authorized_jsonl
    try:
        rows = load(path)
    except (OSError, ValueError):
        raise SystemExit("标注文件无效，请检查格式、大小与读取权限") from None
    print(json.dumps(dict(dataset="external" if path else "synthetic",results=evaluate(rows)),indent=2))
