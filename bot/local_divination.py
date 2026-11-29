# -*- coding: utf-8 -*-
"""本地占卜：塔罗 / 周易 / 运势，全部用密码学随机源真实抽取，不走云端。

云端智能体装技能包经常失败、或把牌面留到下一回合导致只收到半截话。
占卜本质是「真随机 + 牌义/卦义解读」，不需要云端，本地一次给完。
直接交付牌面、卦象与解释，不再把随机结果交给第二次生成。
"""
import secrets

_R = secrets.SystemRandom()

# 大阿尔卡纳 22 张：(名, 正位关键词, 逆位关键词)
MAJOR = [
    ("愚者", "新的开始、冒险、纯真", "犹豫、鲁莽、停滞"),
    ("魔术师", "行动力、创造、掌握资源", "空想、力不从心、拖延"),
    ("女祭司", "直觉、静观、隐藏的信息", "忽视直觉、表面化"),
    ("女皇", "丰盛、滋养、收获", "过度依赖、停滞的产出"),
    ("皇帝", "秩序、掌控、稳定", "僵化、控制欲、失序"),
    ("教皇", "传统、指引、学习", "打破常规、另寻他路"),
    ("恋人", "选择、契合、合作", "失衡、价值观冲突"),
    ("战车", "意志、推进、胜利", "失控、方向分散"),
    ("力量", "耐心、柔克刚、勇气", "自我怀疑、急躁"),
    ("隐士", "内省、沉淀、求索", "孤立、回避"),
    ("命运之轮", "转机、周期、顺势", "阻力、时机未到"),
    ("正义", "公正、因果、权衡", "偏颇、逃避责任"),
    ("倒吊人", "换位、暂停、牺牲", "无谓消耗、僵持"),
    ("死神", "结束与重生、断舍离", "抗拒改变、拖尾"),
    ("节制", "调和、适度、融合", "失衡、极端"),
    ("恶魔", "束缚、诱惑、执念", "挣脱、看清依赖"),
    ("高塔", "突变、打破、重建", "余震、勉强维持"),
    ("星星", "希望、疗愈、愿景", "信心不足、观望"),
    ("月亮", "不安、模糊、潜意识", "拨雾、真相浮现"),
    ("太阳", "明朗、成功、活力", "打折的乐观、延迟"),
    ("审判", "觉醒、复盘、召唤", "自我批判、错过召唤"),
    ("世界", "完成、圆满、整合", "差一步、未收尾"),
]
# 小阿尔卡纳四牌组主题 + 数字 progression
SUITS = [
    ("权杖", "火", "行动与热情", ["起步", "布局", "扩张", "庆祝", "竞争", "胜利", "防守", "加速", "坚持", "重担"]),
    ("圣杯", "水", "情感与关系", ["萌芽", "联结", "欢聚", "倦怠", "失落", "回忆", "幻想", "离开", "满足", "圆满"]),
    ("宝剑", "风", "思维与冲突", ["决断", "僵局", "心伤", "休整", "失利", "过渡", "策略", "受限", "焦虑", "收尾"]),
    ("星币", "土", "物质与实务", ["机会", "平衡", "协作", "守成", "困顿", "给予", "评估", "精进", "独立", "积累"]),
]
COURT = [("侍从", "学习/消息"), ("骑士", "行动/推进"), ("王后", "滋养/掌控"), ("国王", "权威/成熟")]


def _deck():
    cards = [(n, u, r) for (n, u, r) in MAJOR]
    for suit, elem, theme, prog in SUITS:
        for i, kw in enumerate(prog, 1):
            cards.append(("%s%d" % (suit, i), "%s·%s" % (theme, kw), "%s受阻·%s过度" % (theme, kw)))
        for cn, ck in COURT:
            cards.append(("%s%s" % (suit, cn), "%s·%s" % (theme, ck), "%s失衡·%s" % (theme, ck)))
    return cards  # 22 + 4*14 = 78


def _draw(n):
    deck = _deck()
    idx = _R.sample(range(len(deck)), n)
    out = []
    for i in idx:
        name, up, rev = deck[i]
        upright = _R.randrange(2) == 0
        out.append({"name": name, "upright": upright,
                    "meaning": up if upright else rev})
    return out


def tarot(question=""):
    q = str(question or "")
    if any(k in q for k in ("二选一", "选择", "两个", "选哪")):
        positions = ["选项A", "选项B", "建议"]
    elif any(k in q for k in ("单张", "一张", "建议")):
        positions = ["当前建议"]
    else:
        positions = ["过去", "现在", "未来"]
    cards = _draw(len(positions))
    lines = ["抽到了这组牌。"]
    for pos, c in zip(positions, cards):
        lines.append("【%s】%s · %s：%s" % (
            pos, c["name"], "正位" if c["upright"] else "逆位", c["meaning"]))
    lines.append("综合：%s。牌面是参考，路还是你自己走。" % _synth(cards))
    return {"ok": True, "text": "\n".join(lines)}


def _synth(cards):
    advice = cards[-1]
    return "最后这张「%s」给的提示是%s" % (advice["name"], advice["meaning"])


# 八卦（爻从下往上，1 阳 0 阴）→ 名
TRIGRAM = {(1, 1, 1): "乾", (0, 0, 0): "坤", (1, 0, 0): "震", (0, 1, 0): "坎",
           (0, 0, 1): "艮", (0, 1, 1): "巽", (1, 0, 1): "离", (1, 1, 0): "兑"}
# 64 卦名：(上卦, 下卦) → 名
HEX64 = {
    ("乾", "乾"): "乾为天", ("坤", "坤"): "坤为地", ("坎", "震"): "水雷屯", ("艮", "坎"): "山水蒙",
    ("坎", "乾"): "水天需", ("乾", "坎"): "天水讼", ("坤", "坎"): "地水师", ("坎", "坤"): "水地比",
    ("巽", "乾"): "风天小畜", ("乾", "兑"): "天泽履", ("坤", "乾"): "地天泰", ("乾", "坤"): "天地否",
    ("乾", "离"): "天火同人", ("离", "乾"): "火天大有", ("坤", "艮"): "地山谦", ("震", "坤"): "雷地豫",
    ("兑", "震"): "泽雷随", ("艮", "巽"): "山风蛊", ("坤", "兑"): "地泽临", ("巽", "坤"): "风地观",
    ("离", "震"): "火雷噬嗑", ("艮", "离"): "山火贲", ("艮", "坤"): "山地剥", ("坤", "震"): "地雷复",
    ("乾", "震"): "天雷无妄", ("艮", "乾"): "山天大畜", ("艮", "震"): "山雷颐", ("兑", "巽"): "泽风大过",
    ("坎", "坎"): "坎为水", ("离", "离"): "离为火", ("兑", "艮"): "泽山咸", ("震", "巽"): "雷风恒",
    ("乾", "艮"): "天山遁", ("震", "乾"): "雷天大壮", ("离", "坤"): "火地晋", ("坤", "离"): "地火明夷",
    ("巽", "离"): "风火家人", ("离", "兑"): "火泽睽", ("坎", "艮"): "水山蹇", ("震", "坎"): "雷水解",
    ("艮", "兑"): "山泽损", ("巽", "震"): "风雷益", ("兑", "乾"): "泽天夬", ("乾", "巽"): "天风姤",
    ("兑", "坤"): "泽地萃", ("坤", "巽"): "地风升", ("兑", "坎"): "泽水困", ("坎", "巽"): "水风井",
    ("兑", "离"): "泽火革", ("离", "巽"): "火风鼎", ("震", "震"): "震为雷", ("艮", "艮"): "艮为山",
    ("巽", "艮"): "风山渐", ("震", "兑"): "雷泽归妹", ("震", "离"): "雷火丰", ("离", "艮"): "火山旅",
    ("巽", "巽"): "巽为风", ("兑", "兑"): "兑为泽", ("巽", "坎"): "风水涣", ("坎", "兑"): "水泽节",
    ("巽", "兑"): "风泽中孚", ("震", "艮"): "雷山小过", ("坎", "离"): "水火既济", ("离", "坎"): "火水未济",
}


def zhouyi(question=""):
    yao = [sum(_R.choice((2, 3)) for _ in range(3)) for _ in range(6)]
    lines = [v % 2 for v in yao]
    moving = [i + 1 for i, v in enumerate(yao) if v in (6, 9)]
    changed = [bit ^ (i in moving) for i, bit in enumerate(lines, 1)]
    lower = TRIGRAM[tuple(lines[0:3])]
    upper = TRIGRAM[tuple(lines[3:6])]
    name = HEX64.get((upper, lower), "%s上%s下" % (upper, lower))
    txt = ["按三钱法随机起了六爻，从初爻往上。",
           "得卦：%s（上%s下%s）。" % (name, upper, lower),
           "动爻：%s。" % ("、".join(map(str, moving)) if moving else "无（静卦，看本卦）")]
    if moving:
        changed_pair = (TRIGRAM[tuple(changed[3:])], TRIGRAM[tuple(changed[:3])])
        txt.append("变卦：%s。" % HEX64[changed_pair])
    txt.append("卦义参考：%s。" % _hex_brief(name))
    return {"ok": True, "text": "\n".join(txt)}


def _hex_brief(name):
    if "泰" in name: return "通泰，宜推进"
    if "否" in name: return "闭塞，宜守不宜攻"
    if "既济" in name: return "已成，防盛极而衰"
    if "未济" in name: return "未成，尚需努力"
    if "谦" in name: return "谦逊得利"
    if "困" in name: return "处困，守正待时"
    if "革" in name: return "宜变革"
    if "恒" in name: return "宜持久"
    return "顺势而为，守正待机"


def fortune(question=""):
    dims = ["事业", "感情", "财运", "健康"]
    lines = ["给你抽了一个今日参考。"]
    scores = []
    for d in dims:
        score = 55 + _R.randrange(41)  # 55-95
        scores.append(score)
        lines.append("【%s】%d 分 · %s" % (d, score, _fortune_tip(d, score)))
    avg = sum(scores) / len(scores)
    overall = "可以主动推进" if avg >= 82 else "适合按自己的节奏来" if avg >= 70 else "适合先做确定的事"
    lines.append("整体%s。分数只作娱乐参考。" % overall)
    return {"ok": True, "text": "\n".join(lines)}


def _fortune_tip(d, s):
    hi = s >= 75
    tips = {
        "事业": ("宜主动推进、谈合作", "宜稳守、把旧事收尾"),
        "感情": ("宜表达、约见面", "宜给彼此空间、别急"),
        "财运": ("宜正财、落袋为安", "宜节流、别冲动消费"),
        "健康": ("宜运动、早睡", "宜休息、别熬夜"),
    }
    return tips[d][0 if hi else 1]


def run_local(key, question=""):
    if key == "tarot":
        return tarot(question)
    if key == "zhouyi":
        return zhouyi(question)
    if key == "fortune":
        return fortune(question)
    return {"ok": False, "text": "", "error": "no_local_impl"}
