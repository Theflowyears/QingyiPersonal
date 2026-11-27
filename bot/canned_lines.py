"""固定话术池：同一类意思每次换个说法，别让她听起来像客服。

生产现场（2026-11-17 21:10）：两轮对话回了

    这个我查一下，等一下喵~
    ……这次没捞着，今天都干了啥我这边没查到能拿出来的记录

第一句是三句硬编码里的固定一句，谁来问都是同一串；第二句虽然由模型生成，
但被「等一下 → 没查到」这条流水线逼成了交代口吻。用户的要求很直接：
**该走工具的正常请求，也要每次用不同的话表达同一个意思。**

这个模块只管「先接住的那一句」。选词规则：
  · 每类一池，池内轮换；
  · 按 (类别, 会话) 记住最近用过的三条，优先挑没说过的那条；
  · 同一会话里连着用，绝不会连着两次一样。
它不做语义判断，也不改任何决策——决策该不该查、查什么，仍由 bridge 决定。
"""

import random
import threading

_LOCK = threading.Lock()
_RECENT = {}
_KEEP = 3                      # 每个会话记住最近几条，避免连着复读

# 池里的句子都要满足两点：说清「要等一下」，且不带客服腔。
POOLS = {
    # 联网查资料前先应一声
    "lookup_search": (
        "等本鱼捞一下…",
        "让我翻翻，别催。",
        "这个得看看，稍等。",
        "行，我去瞄一眼。",
        "给我半分钟，查完就说。",
        "等等，我先翻翻再说。",
        "唔…先查一下，很快。",
    ),
    # 看天气（她住机房，别说「抬头看天」这类做不到的动作）
    "lookup_weather": (
        "我看看现在什么天气。",
        "等会儿，查下外面的天。",
        "让我确认下气温，马上。",
        "这个查一下就有，稍等。",
        "先看一眼预报。",
    ),
    # 起卦/占卜
    "lookup_divine": (
        "让我起个卦，别说话。",
        "这个要认真算，等我一会儿。",
        "牌还没洗完，稍等。",
        "先静一下，我算算。",
        "给我一点时间，这个急不得。",
    ),
    # 结果已经发过了
    "already_delivered": (
        "刚才说过了，往上翻翻。",
        "这个刚讲过啦。",
        "结果已经在上面了。",
        "往上一条看，我发过了。",
    ),
    # 上一个任务还没收尾
    "busy_previous": (
        "上一个还没弄完呢，等我一下。",
        "手头这个还没收尾，马上。",
        "前一个还差一点，别急。",
        "等我把这个弄完，很快。",
    ),
    # 学会一张表情包的意思之后的回应（原来是一句写死的「我记下了」）
    "image_noted": (
        "哦，原来这表情是这个意思，记下了。",
        "……行吧，这梗我收了。",
        "懂了，下回我也这么损人。",
        "原来如此，本鱼记仇也记梗。",
        "这张的用法我懂了，别后悔。",
    ),
}


def pick(kind, key="", *, avoid_recent=_KEEP):
    """挑一句。池子不存在就返回空串，调用方自己回落到旧文案。"""
    pool = POOLS.get(kind)
    if not pool:
        return ""
    with _LOCK:
        used = _RECENT.setdefault((kind, str(key or "")), [])
        fresh = [x for x in pool if x not in used]
        choice = random.choice(fresh) if fresh else random.choice(list(pool))
        used.append(choice)
        del used[:-max(1, int(avoid_recent))]
        return choice


def reset(kind=None, key=None):
    """测试用：清掉轮换记忆。"""
    with _LOCK:
        if kind is None:
            _RECENT.clear()
            return
        for k in [k for k in _RECENT if k[0] == kind and (key is None or k[1] == str(key))]:
            _RECENT.pop(k, None)
