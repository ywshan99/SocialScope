"""Portable plain text and JSON. Never render rich content from source strings."""
import json
import unicodedata

from .analysis import SparseSeries


def clean(value):
    return "".join(c if unicodedata.category(c)[0] not in ("C","Z") else " " for c in value)


def style(row):
    return "  ".join(label+" "+str(int(row[key])) for label,key in
        [("有标题","titled"),("多行","multiline"),("含标签","hashtag"),("含叹号","exclamation")])


class ReportEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj,SparseSeries):
            return list(obj)
        return super().default(obj)


def stream(d, fmt):
    """Bound serialized output buffers independently of the number of records."""
    parts = ReportEncoder(ensure_ascii=False, separators=(",", ":")).iterencode(d) if fmt == "json" else text_parts(d)
    buffer = bytearray()
    for part in parts:
        buffer.extend(part.encode("utf8"))
        if len(buffer) >= 65536:
            yield bytes(buffer)
            buffer.clear()
    if buffer:
        yield bytes(buffer)


def text_parts(d):
    yield "\ufeff"
    stats = d["stats"]
    scope = d["scope"]
    unit = {"day":"日","week":"周","month":"月"}[d["unit"]]
    lines = ["SocialScope  ·  跨平台内容趋势报告", d["schema"], f"快照 {d['token']}",
             f"生成时间 {d['generated_at']}", f"分析对象 #{scope['subject_id']}  {d['subject']}",
             f"{d['start']} 至 {d['end']}  UTC+{scope['offset']}  按{unit}统计",
             "筛选平台  " + ("、".join(scope["platforms"]) or "全部手动关联平台"),
             "仅含当前版本、授权有效且已审核通过的发布。每条发布计一次，同文不合并。",
             "无日期记录按所选平台全期计数，未通过与失效记录按日期范围计数。",
             f"无日期 {d['excluded']['undated']}  未通过或未分析 {d['excluded']['unapproved']}  失效 {d['excluded']['stale']}",
             f"发布 {stats['count']} 条  活跃 {stats['active_days']} 天  有主题 {stats['with_topic']} 条  跨平台同文 {d['cross_groups']} 组",
             f"正文长度中位数 {stats['median_chars']} 字  含问号 {stats['questions']} 条  周末 {stats['weekend']} 条",
             "正文长度去除空白。主题口径见归并规则。首末周期可能不完整，零值只表示样本中没有记录。",
             "发布规律只描述选中样本。不能据此推断身份、转载方向、动机或平台总体表现。",
             "", "一  主要观察"]
    lines.insert(-2, f"应用 {len(d['aliases'])} 条归并规则" if scope["merged"] else "按原词统计，未应用归并")
    for rule in d["aliases"]:
        for key,label in [("original","原词"),("canonical","归入")]:
            a = rule[key]
            loc = a["source"]
            lines.insert(-2, f"规则 #{rule['id']} {label}「{a['name']}」 #{a['id']} v{a['version']} 任务 #{a['job_id']} 审核版本 {a['revision']} "
                         f"{loc['kind']} 偏移 {loc['offset']} 识别任务 {loc['run'] or '—'} 证据 {loc['evidence'] or '—'} SHA-256 {loc['sha']}")
    lines.append("两期的统计仅代表已纳入发布，平台构成与审核进度可能影响对比。" if "previous" in d else "各项均按发布计数。")
    lines.append("创作特征（条）  "+style(stats))
    if "previous" in d:
        change = d["changes"]
        rate = str(change["percent"])+"%" if change["percent"] is not None else "基期为零，不计算变化率"
        lines.append(f"等长对比  发布增减 {change['delta']:+d} 条  {rate}  占比分母为各期全部发布")
        for group,label in [("platforms","平台"),("topics","主题")]:
            for x in change[group]:
                points = str(x["points"])+" 个百分点" if x["points"] is not None else "—"
                lines.append(f"{label}「{x['name']}」 基期 {x['before']} → 本期 {x['after']}  占比变化 {points}")
    yield from section(lines,d)
    if "previous" in d:
        prev = d["previous"]
        lines.extend(["","附录  基期报告",f"{prev['start']} 至 {prev['end']}  发布 {prev['stats']['count']} 条",
            f"未通过或未分析 {prev['excluded']['unapproved']}  失效 {prev['excluded']['stale']}",
            "创作特征（条）  "+style(prev["stats"])])
        yield from section(lines,prev)


def section(lines, d):
    for f in d["findings"]:
        lines.extend([f["label"]+"  "+f["summary"], "依据  "+" ".join(f"#{i}" for i in f["ids"])])
    lines += ["","二  时间序列（周期起始日与发布条数）"]
    lines.extend(f"{k}  {v}" for k,v in zip(d["periods"],d["counts"]))
    lines += ["","三  平台对比"]
    for p in d["platforms"]:
        lines.append(f"{p['platform']}  {p['count']} 条  {p['active_days']} 个活跃日  正文中位数 {p['median_chars']} 字  含问号 {p['questions']} 条  周末 {p['weekend']} 条")
        lines.append(style(p))
        gap = str(p["median_gap"])+" 小时" if p["median_gap"] is not None else "样本不足"
        lines.append(f"发布间隔中位数 {gap}  发布高峰小时 " + "、".join(f"{h:02}:00" for h in p["peak_hours"]))
        lines.append("高频主题  " + ("、".join(f"{name}（{n}）" for name,n in p["topics"]) or "无"))
        lines.append("按上述周期  "+" / ".join(map(str,p["series"])))
    lines += ["","四  主题演化（与上述周期一一对应）"]
    for line in lines:
        yield clean(line)+"\n"
    lines.clear()
    for t in d["topics"]:
        yield clean(t["name"]+"  "+" / ".join(map(str,t["series"])))+"\n"
    lines += ["","五  发布时段（周一到周日，每行按 00 至 23 时）"]
    lines.extend("周"+day+"  "+" / ".join(map(str,hours)) for day,hours in zip("一二三四五六日",d["heat"]))
    lines += ["","六  证据目录（仅作定位，导出副本需自行保管）"]
    for line in lines:
        yield clean(line)+"\n"
    lines.clear()
    for r in d["records"]:
        src = r["source"]
        lines.append(f"#{r['id']} v{r['version']}  {r['platform']}  账号 #{r['account_id']}  {r['stamp']}  {r['chars']} 字  含问号 {'是' if r['question'] else '否'}  同文组 {r['cross'] or '—'}")
        lines.append(f"任务 #{r['job_id']}  审核版本 {r['revision']}  审核时间 {r['reviewed_at']}  {r['models']}")
        lines.append(f"导入文件 SHA-256 {r['file_sha']}  原记录序号 {r['position']}  来源指纹 {r['fingerprint']}")
        lines.append(style(r))
        if src:
            lines.append(f"原词「{r['raw_topic']}」  统计主题「{r['topic']}」  {src['kind']}  字符偏移 {src['offset']}  识别任务 {src['run'] or '—'}  证据 {src['evidence'] or '—'}  SHA-256 {src['sha']}")
        for line in lines:
            yield clean(line)+"\n"
        lines.clear()
