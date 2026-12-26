"""Deterministic publication metrics; no profiling or inferred identities."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from statistics import median

from fastapi import HTTPException


def bucket(day, unit):
    if unit == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if unit == "month" else day


def periods(start, end, unit):
    day = bucket(start, unit)
    last = bucket(end, unit)
    result = []
    while True:
        result.append(day.isoformat())
        if len(result) > 366:
            raise HTTPException(422, "超过 366 个周期，请缩短日期范围或改用较大粒度")
        if day == last:
            return result
        if unit == "month":
            day = date(day.year + int(day.month == 12), day.month % 12 + 1, 1)
        else:
            day += timedelta(days=7 if unit == "week" else 1)


def profile(rows):
    times = sorted(r["stamp"] for r in rows)
    days = {stamp[:10] for stamp in times}
    instants = [datetime.fromisoformat(stamp) for stamp in times]
    gaps = [(b-a).total_seconds()/3600 for a,b in zip(instants,instants[1:])]
    hours = Counter(r["hour"] for r in rows)
    top = max(hours.values(), default=0)
    return dict(count=len(rows), active_days=len(days),
                median_gap=round(median(gaps),2) if gaps else None,
                median_chars=median(r["chars"] for r in rows) if rows else None,
                **{k:sum(r.get(k,False) for r in rows) for k in ("titled","multiline","hashtag","exclamation")},
                questions=sum(r["question"] for r in rows),
                weekend=sum(r["weekday"] >= 5 for r in rows),
                peak_hours=sorted(h for h,v in hours.items() if v == top),
                peak_count=top, with_topic=sum(bool(r["topic"]) for r in rows))


class SparseSeries:
    """Render one dense axis on demand during export."""
    __slots__ = ("axis", "counts")

    def __init__(self, axis, counts):
        self.axis = axis
        self.counts = counts

    def __iter__(self):
        return (self.counts[k] for k in self.axis)


def aggregate(rows, start, end, unit, *, mode="full"):
    rows.sort(key=lambda r: (r["stamp"], r["id"]))
    if rows:
        start = start or rows[0]["stamp"][:10]
        end = end or rows[-1]["stamp"][:10]
    axis = []
    if start and end:
        a,b = date.fromisoformat(start), date.fromisoformat(end)
        if unit == "auto":
            unit = "day" if (b-a).days < 45 else "week" if (b-a).days < 180 else "month"
        axis = periods(a, b, unit)
    by_platform = defaultdict(list)
    by_topic = defaultdict(Counter)
    copies = defaultdict(list)
    counts = Counter()
    heat = [[0]*24 for _ in range(7)]
    for r in rows:
        key = bucket(date.fromisoformat(r["stamp"][:10]), unit).isoformat()
        r["period"] = key
        counts[key] += 1
        by_platform[r["platform"]].append(r)
        if r["topic"]:
            by_topic[r["topic"]][key] += 1
        if r["body_hash"]:
            copies[r["body_hash"]].append(r)
        heat[r["weekday"]][r["hour"]] += 1

    def series(counter):
        return [counter[k] for k in axis]

    platforms = []
    for name, members in sorted(by_platform.items(), key=lambda p: (-len(p[1]),p[0])):
        topics = Counter(r["topic"] for r in members if r["topic"])
        platforms.append(dict(platform=name, **profile(members),
                              series=series(Counter(r["period"] for r in members)),
                              topics=topics.most_common(3)))
    topics = []
    for name,c in sorted(by_topic.items(),key=lambda x:(-sum(x[1].values()),x[0])):
        if mode == "compact" and len(topics) >= 100:
            break
        values = SparseSeries(axis,c) if mode == "stream" else series(c)
        topics.append(dict(name=name, count=sum(c.values()), series=values))
    cross = [group for group in copies.values() if len({r["platform"] for r in group}) > 1]
    for i,group in enumerate(cross,1):
        for r in group:
            r["cross"] = i
    stats = profile(rows)
    findings = []

    def add(label, summary, support):
        findings.append(dict(label=label, summary=summary, ids=[r["id"] for r in support]))

    if rows:
        peak = max(counts.values())
        peaks = [k for k in axis if counts[k] == peak]
        add("发布高点", f"{peaks[0]} 起的周期有 {peak} 条发布" +
            (f"，共有 {len(peaks)} 个周期并列最高。" if len(peaks)>1 else "，为范围内最高。"),
            [r for r in rows if counts[r["period"]] == peak])
        if len(axis) >= 2 and (counts[axis[-2]] or counts[axis[-1]]):
            left, right = axis[-2:]
            diff = counts[right]-counts[left]
            change = f"{diff/counts[left]:+.1%}" if counts[left] else "前期为零，不计算变化率"
            add("最近两期", f"{left} 与 {right} 起的两个周期分别有 {counts[left]} 条和 {counts[right]} 条发布"
                f"（{change}）。边界周期可能不完整。",
                [r for r in rows if r["period"] in (left,right)])
        if len(rows) > 1:
            gap = stats["median_gap"]
            add("发布间隔", f"按时间排序后，相邻 {len(rows)-1} 个间隔的中位数为 {gap} 小时。同一时刻的跨平台发布也计入。",
                rows)
        if topics:
            lead = topics[0]
            names = {name for name,c in by_topic.items() if sum(c.values()) == lead["count"]}
            add("高频主题", f"「{lead['name']}」出现 {lead['count']} 次，占全部发布的 "
                f"{lead['count']/len(rows):.1%}。" + (f"共 {len(names)} 个主题并列。" if len(names)>1 else ""),
                [r for r in rows if r["topic"] in names])
            observed = [k for k in axis if counts[k]]
            if len(observed) >= 2:
                left,right = observed[0],observed[-1]
                def delta(name):
                    c = by_topic[name]
                    return c[right]/counts[right] - c[left]/counts[left]
                changed = max(by_topic, key=lambda name: abs(delta(name)))
                if abs(delta(changed)) > 1e-9:
                    add("主题变化", f"首末有发布周期（{left}、{right}）中，「{changed}」占比从 "
                        f"{by_topic[changed][left]/counts[left]:.1%} 变为 "
                        f"{by_topic[changed][right]/counts[right]:.1%}。两期样本量分别为 {counts[left]}、{counts[right]} 条。",
                        [r for r in rows if r["period"] in (left,right)])
        if len(platforms)>1:
            longest = max(platforms,key=lambda p:p["median_chars"])
            shortest = min(platforms,key=lambda p:p["median_chars"])
            if longest["median_chars"] != shortest["median_chars"]:
                add("正文长度", f"「{longest['platform']}」正文中位数 {longest['median_chars']} 字，"
                    f"「{shortest['platform']}」为 {shortest['median_chars']} 字。",
                    [r for r in rows if r["platform"] in (longest["platform"], shortest["platform"])])
        if cross:
            add("跨平台同文", f"发现 {len(cross)} 组去空白后正文相同的跨平台发布，"
                f"涉及 {sum(map(len,cross))} 条记录。", [r for r in rows if r["cross"]])
    return dict(start=start, end=end, unit=unit, periods=axis, counts=series(counts),
                stats=stats, cross_groups=len(cross), heat=heat, platforms=platforms,
                topic_count=len(by_topic), topics=topics, findings=findings, records=rows)

