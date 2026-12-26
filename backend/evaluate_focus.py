"""Synthetic regression for candidate truncation, not an external quality estimate."""
import json
from app.trends.suggestions import candidates
from app.semantic.runtime import providers
from evaluate_topics import FIXTURES


def run():
    if not providers.items["embedding"].ready():
        raise SystemExit("请先安装本地 BGE 权重")
    pairs = FIXTURES["topic"][:8]
    # Both synonyms occur once, behind 144 labels seen three times apiece.
    topics = [a+b for a in ("山地","滨海","城市","乡村","生态","古代","现代","民间","欧洲","亚洲","校园","社区")
              for b in ("文化","艺术","规划","运动","美食","公园","道路","旅游","音乐","舞蹈","展览","活动")]
    rows = [dict(raw_topic=word,job_id=i*3+j+1) for i,word in enumerate(topics) for j in range(3)]
    start = len(rows)+1
    rows.extend(dict(raw_topic=word,job_id=start+i) for i,word in enumerate(w for p in pairs for w in p))
    report = dict(records=rows,aliases=[])
    baseline = candidates(report)
    def rank(result, left, right):
        return next((i for i,pair in enumerate(result["pairs"],1)
                     if {pair["source"],pair["target"]} == {left,right}),None)
    standard,focused,above = 0,0,0
    for i in range(len(pairs)):
        left = start+i*2
        standard += rank(baseline,left,left+1) is not None
        result = candidates(report,left)
        pos = rank(result,left,left+1)
        focused += pos is not None
        above += bool(pos and result["pairs"][pos-1]["score"]>=.75)
    print(json.dumps(dict(dataset="synthetic",total=baseline["total"],target_pairs=len(pairs),
                          baseline_hits=standard,focus_top12_hits=focused,focus_visible_hits=above)))


if __name__ == "__main__":
    run()
