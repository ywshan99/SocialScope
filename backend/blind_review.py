"""Prepare two offline review workbooks or aggregate their independent decisions."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import secrets
from typing import Literal
from uuid import uuid4

from pydantic import Field

from app.ai.contracts import Strict
from app.importer import unique_keys
from evaluate_topics import Judgment, agreement, evaluate, FIXTURES

ROOT = Path(__file__).resolve().parent.parent
RANDOM = secrets.SystemRandom()


class Sample(Strict):
    kind: Literal["topic", "copy"]
    left: str = Field(min_length=1,max_length=4096)
    right: str = Field(min_length=1,max_length=4096)
    frequency: int | None = Field(default=None,gt=0)
    platform: Literal["same","cross","unknown"] = "unknown"


class VoteFile(Strict):
    batch: str
    reviewer: Literal["A","B"]
    votes: dict[str,Literal["yes","no","unsure"]]


def read(path, limit=8_000_000):
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError
    return path.read_text(encoding="utf-8-sig")


def load_samples(path):
    if path is None:
        return [Sample(kind=k,left=a,right=b) for k,pairs in FIXTURES.items() for a,b in pairs]
    result = []
    seen = set()
    for line in read(path).splitlines():
        row = Sample.model_validate(json.loads(line, object_pairs_hook=unique_keys))
        if not row.left.strip() or not row.right.strip() or len(result)>=2000:
            raise ValueError
        if row.kind=="topic" and max(len(row.left),len(row.right))>20:
            raise ValueError
        key = row.kind,tuple(sorted((row.left,row.right)))
        if key in seen:
            raise ValueError
        seen.add(key)
        result.append(row)
    if not result:
        raise ValueError
    return result


def prepare(folder, path=None):
    if folder.resolve().is_relative_to(ROOT):
        raise ValueError
    rows = load_samples(path)
    template = Path(__file__).with_name("blind_review.html").read_text(encoding="utf8")
    folder.mkdir(parents=True,exist_ok=False)
    batch = uuid4().hex
    source = "authorized" if path else "synthetic"
    manifest = {"batch":batch,"dataset":source,"items":[]}
    assignments = {"A":[],"B":[]}
    for row in rows:
        record = {"sample":row.model_dump()}
        for reviewer,items in assignments.items():
            key = uuid4().hex
            record[reviewer] = key
            sides = [row.left,row.right]
            RANDOM.shuffle(sides)
            items.append(dict(id=key,kind=row.kind,left=sides[0],right=sides[1]))
        manifest["items"].append(record)
    (folder/"private.json").write_text(json.dumps(manifest,ensure_ascii=False),encoding="utf8")
    for reviewer, items in assignments.items():
        RANDOM.shuffle(items)
        document = dict(reviewer=reviewer,batch=batch,items=items,dataset=source)
        # A raw closing script tag must never be able to escape this inert JSON element.
        payload = json.dumps(document,ensure_ascii=True).replace("<","\\u003c").replace(">","\\u003e")
        (folder/f"review-{reviewer}.html").write_text(template.replace("__ASSIGNMENT__",payload),encoding="utf8")
    return {"dataset":source, "count":len(rows)}


def summarize(index, first, second, score=False):
    manifest = json.loads(read(index,limit=12_000_000),object_pairs_hook=unique_keys)
    rows = manifest["items"]
    if not 1<=len(rows)<=2000:
        raise ValueError
    votes = {}
    for file in (first,second):
        ballot = VoteFile.model_validate(json.loads(read(file),object_pairs_hook=unique_keys))
        expected = {row[ballot.reviewer] for row in rows}
        if (ballot.batch != manifest["batch"] or ballot.reviewer in votes or
                len(expected)!=len(rows) or set(ballot.votes)!=expected):
            raise ValueError
        votes[ballot.reviewer] = ballot.votes
    by_group = defaultdict(list)
    consensus = []
    for entry in rows:
        s = Sample.model_validate(entry["sample"])
        a,b = (votes[k][entry[k]] for k in ("A","B"))
        labels = None if "unsure" in (a,b) else Judgment(
            kind=s.kind,left=s.left,right=s.right,label=a=="yes",second=b=="yes")
        frequency = "unknown" if s.frequency is None else "low" if s.frequency<=2 else "regular"
        for group in (s.kind,s.kind+"/platform/"+s.platform,s.kind+"/frequency/"+frequency):
            by_group[group].append(labels)
        if labels and a==b:
            consensus.append(labels)
    groups = {}
    for name,items in sorted(by_group.items()):
        decided = [r for r in items if r is not None]
        groups[name] = dict(total=len(items),unsure=len(items)-len(decided),
                            disagreements=sum(r.label!=r.second for r in decided),metrics=agreement(decided))
    return dict(dataset=manifest["dataset"],groups=groups,consensus=len(consensus),
                consensus_only=evaluate(consensus) if score and consensus else None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    commands = cli.add_subparsers(dest="command",required=True)
    create = commands.add_parser("prepare")
    create.add_argument("folder",type=Path)
    create.add_argument("--authorized-jsonl",type=Path)
    combine = commands.add_parser("summarize")
    for name in ("index","first","second"):
        combine.add_argument(name,type=Path)
    combine.add_argument("--score",action="store_true")
    args = cli.parse_args()
    try:
        result = (prepare(args.folder,args.authorized_jsonl) if args.command=="prepare"
                  else summarize(args.index,args.first,args.second,args.score))
    except (ValueError, OSError, KeyError, TypeError, RecursionError):
        raise SystemExit("请检查输入格式、批次和答卷完整性。生成目录须在仓库外且尚不存在。") from None
    print(json.dumps(result,indent=2))
