"""Offline, explicitly synthetic Chinese relevance judgments. No user DB access."""
import json
import numpy as np
from app.semantic.ranking import blend, calibrate, metrics, windows
from app.ai.contracts import Settings
from app.semantic.engine import analyze
from app.semantic.runtime import embed, unit, ready, BGE, LLM, release
from app.semantic.ranking import WIDTH
from app.semantic.sources import split

# Single relevant document per query, plus distractors sharing vocabulary.
CASES = [
 ("自行车环湖游", "沿着西湖骑行，清晨出发，傍晚回到湖畔。"),
 ("怎样缓解面团不发酵", "酵母失效会让面包发不起来，换新酵母并放在温暖处。"),
 ("航班取消退票", "航空公司取消了班机，旅客可以申请全额退款。"),
 ("宠物猫喝水少", "给小猫换成流动饮水机，也可以增加湿粮比例。"),
 ("相机拍星空", "拍摄银河需要三脚架和长曝光，手动调整焦距。"),
 ("港口货物运输", "集装箱船抵达码头后，货物转运至物流园。"),
 ("古籍修复", "修补虫蛀的古书需要选择相似纤维的纸张。"),
 ("地铁末班车时间", "城市轨道交通今晚延长运营，最后一班列车在午夜发出。"),
 ("给番茄授粉", "温室里的西红柿开花后轻轻摇动花枝帮助花粉传播。"),
 ("海龟保护区", "海边设置围栏保护绿海龟的产卵地点。"),
 ("提琴琴弓保养", "练琴结束后松开弓毛，用软布擦拭松香粉末。"),
 ("修复漏水的屋顶", "瓦片破损造成雨水渗进阁楼，更换裂瓦并密封缝隙。"),
]
DISTRACTORS = ["湖畔酒店预订","面包烘焙设备展览","航班餐饮菜单","流浪猫领养",
               "相机镜头报价","港口日落摄影","图书馆借书证办理","火车票优惠",
               "番茄炒鸡蛋","海边游泳","音乐会购票指南","阁楼室内装修"]
TRAIN = [
 ("周日到杭州西湖骑车，沿湖拍照。","星期天在杭州西湖骑车，沿途拍照。",1),
 ("本周六书店举行读者分享会","本周六，书店将举行读者分享会！",1),
 ("把燕麦和牛奶混合，放冰箱冷藏过夜","燕麦加入牛奶搅匀，放入冰箱冷藏一夜",1),
 ("博物馆开放时间为上午九点到下午五点","博物馆开放时间：早九点至下午五点",1),
 ("今天去公园散步拍花","今天去公园散步拍花。",1),
 ("海边日出摄影记录","海边日出摄影记录！",1),
 ("周末书店读者分享会报名","周末书店读者分享会取消",0),
 ("今天发布新相机评测","今天发布新手机评测",0),
 ("图书馆明天正常开放","图书馆明天暂停开放",0),
 ("周日上午九点训练","周五晚上八点训练",0),
 ("西湖骑行路线推荐","西湖游船路线推荐",0),
 ("美味早餐牛奶燕麦","湖边风景照片",0)]
TEST = [
 ("周末去山里露营看日出","周末去山里露营，看日出！",1),
 ("雨天开车注意安全，保持车距","下雨天开车需注意安全，保持车距。",1),
 ("北京新展览周五开幕","北京新展览将于周五开幕",1),
 ("今天的猫咪领养活动圆满结束","今天的猫咪领养活动圆满结束啦",1),
 ("今晚演出照常进行","今晚演出延期举行",0),
 ("湖边骑行安全指南","湖边跑步安全指南",0),
 ("明天上午开放报名","明天下午截止报名",0),
 ("雨后山谷出现彩虹","牛奶面包做法",0)]


def extraction(docs):
    # Manual anchors for a reproducible, strict proxy, not a human quality rating.
    anchors = ["西湖 骑行", "酵母 面包", "航空公司 班机 退款", "饮水机 小猫 湿粮",
               "银河 三脚架 长曝光", "集装箱 码头 物流园", "修补 古书 纸张",
               "轨道交通 列车 运营", "西红柿 花粉", "海龟 产卵", "弓毛 松香", "瓦片 裂瓦 阁楼"]
    counts = dict(topic=0, keyword_or_topic=0, summary=0, verified_claims=0)
    for body, reference in zip(docs[:len(CASES)], anchors, strict=True):
        parts = list(split(body,kind="正文"))[:24]
        if len(body)>WIDTH:
            parts.extend(dict(kind="正文",text=s,offset=i) for i,s in windows(body))
        _, (device, _, claims) = analyze(body, parts, Settings(min_free_mb=2048), lambda *_: None)
        counts["verified_claims"] += len(claims)
        for field,kinds in (("topic",["主题"]),("keyword_or_topic",["主题","关键词"]),("summary",["摘要"])):
            counts[field] += int(any(word in c["text"] for c in claims if c["kind"] in kinds
                                     for word in reference.split()))
    release(True)
    return dict(counts, device=device, cases=len(anchors))


def evaluate():
    if not ready(BGE) or not ready(LLM):
        raise RuntimeError("请先安装校验本地 BGE 和 Qwen 权重")
    cache = {}
    docs = [("展览日记，今天整理了活动现场的照片。" * 35 if i >= 6 else "") + s
            for i,(_,s) in enumerate(CASES)] + DISTRACTORS
    queries = ["为这个句子生成表示以用于检索相关文章："+q for q,_ in CASES]
    old = [[p["text"] for p in split(d)][:24] for d in docs]
    chunks = [[s for _,s in windows(d)] for d in docs]
    pairs = TRAIN + TEST
    strings = list(dict.fromkeys(queries + [s for group in old+chunks for s in group]
                                 + [s for a,b,_ in pairs for s in (a,b)]))
    for i in range(0,len(strings),16):
        batch = strings[i:i+16]
        cache.update(zip(batch, embed(batch), strict=True))
    def center(group):
        return unit(np.mean([cache[s] for s in group],axis=0))
    ranks = [[],[]]
    for i,query in enumerate(queries):
        q = cache[query]
        base = [center(g) @ q for g in old]
        new = [blend(center(g) @ q, max(cache[s].astype('<f2').astype('f4') @ q for s in g), CASES[i][0] in d)
               for g,d in zip(chunks, docs)]
        for scores, output in zip([base,new],ranks):
            output.append(sorted(range(len(docs)), key=lambda j:-scores[j]).index(i)+1)
    def report(values):
        return {"hit@1":float(np.mean(np.array(values)<=1)), "hit@3":float(np.mean(np.array(values)<=3)),
                "mrr":float(np.mean(1/np.array(values))), "ranks":values}
    def observations(data):
        return [label for _,_,label in data], [float(cache[a] @ cache[b]) for a,b,_ in data]
    threshold = calibrate(*observations(TRAIN))
    return dict(extraction=extraction(docs), queries=len(queries), documents=len(docs), baseline=report(ranks[0]), hybrid=report(ranks[1]),
                calibration_pairs=len(TRAIN), threshold=threshold, train=metrics(*observations(TRAIN), threshold), train_old=metrics(*observations(TRAIN),.93), test_pairs=len(TEST),
                old=metrics(*observations(TEST), .93), calibrated=metrics(*observations(TEST),threshold))


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))

