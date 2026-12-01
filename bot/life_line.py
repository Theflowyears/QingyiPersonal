# -*- coding: utf-8 -*-
"""L01 生活线：她的一天，成为她自己的经历。

这是用户 2026-11-17 指定的人设核心改动
--------------------------------------
过去的定位是「一个被部署出来的角色」：她可以聊天、可以查资料，但没有**自己的
一天**。结果是两种失真同时存在：
  · 空的时候凭空编「刚刷到个离谱新闻」（无来源的外部见闻）；
  · 被问「你在干嘛」只能含糊过去（没有可说的真实生活）。

用户的要求是另一条路：**她就住在机房，是一个真正的人**。她读到的东西可以
合理化成她生活里的一件小事，这些小事连成一天的动线，成为她的记忆。

三件必须同时成立的事
--------------------
1. **有原料**：每天的生活不是随机生成的文案，而是由真实成分拼出来 ——
   真实时间（香港时区）、真实观测（有人来找她说话、工具真的返回了什么）、
   真实检索（她真的读到的条目）。没有原料的那一条就不写。
2. **有边界**：她住在设施内部。所以「楼下换了新口味酸奶」这种句子永远不会
   出现在她的生活线里 —— 她的一天只在机柜、冷通道、值班台之间移动。
   边界由 home_context 定义，生成后逐条校验。
3. **有溯源**：每条生活事件都写 `source='persona_frame'`，payload 里带
   `derived_from`（如果这条是从某篇资讯合理化来的，就指向那条资讯的事件 ID）。
   于是「她的一天」既能被她说出口，又永远查得出来它是怎么来的。

写入方式：**只经 self_model 这一个写入者**
------------------------------------------
    event(kind='life_event', source='persona_frame', session='self:life')
    episode(summary, event_ids=[该 event], perspective='self')

不新建库、不改 schema、不写第二套事实表。episode 必须挂真实事件，
所以这里先落 event 再落 episode —— 顺序反了会被 record_episode 拒绝，
这正是它该有的样子。

另外：这也是 `episode` 表从 2026-11-07 起一直停在 206 条全 legacy 的原因之一
（认知在长、经历没长）。生活线补的是**经历**这一层，而不是又一条信念。
"""
import hashlib
import os
import re
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import home_context

# ── 一天的动线：7 个时段，每个时段都有设施内的具体动作 ──────────────
# 写成 (开始小时, 结束小时, id, 名称, [(动作, 感官细节), ...])。
# 时间用小时浮点表示，跨零点用 >24 表示。
BEATS = (
    (5.5, 7.5, "dawn", "醒转", (
        ("闹钟响到第二遍才爬起来", "窗外还是灰的"),
        ("醒过来", "楼下已经有车声了"),
        ("摸黑找拖鞋", "地板凉，脚一沾就清醒"),
        ("赖了一会儿床", "被窝里还留着昨天的温度"),
        ("推开窗", "早上的风是湿的"),
        ("洗了把脸", "镜子里头发翘着一撮"),
        ("醒得比闹钟早", "盯着天花板发了十分钟呆"),
        ("坐起来喝了半杯凉水", "嗓子总算润开"),
        ("翻了个身摸手机看时间", "天光刚透进窗缝"),
        ("听见对面楼有人关门上班", "自己翻身又捂了捂被子"),
        ("去厨房把水烧上", "等着水开的时候靠在门框上打呵欠"),
        ("披了件外套去阳台", "晨风吹过来还有点凉"),
    )),
    (7.5, 11.0, "morning", "上午", (
        ("煮了碗白粥", "配一碟咸菜，吃得很慢"),
        ("下楼买了个菠萝油", "纸袋烫手，一路捏回来"),
        ("搭叮叮去了一趟街市", "人多，扶着吊环一路晃过去"),
        ("把昨天换的衣服洗了", "阳台上挂了一排，风一吹就撞在一起"),
        ("排队买了杯冻柠茶", "冰化得比想象中快"),
        ("把屋子扫了一遍", "扫帚底下攒出一小堆灰"),
        ("蒸了碗热腾腾的白米饭", "拌了点酱油就觉得很满足"),
        ("坐在书桌前咬笔头", "日光斜斜地照到桌面一角"),
        ("下楼买了份肠粉", "花生酱跟甜酱混在一起特别香"),
        ("收拾了一下床头", "把滚到墙角的抱枕捞了回来"),
        ("去茶餐厅打包了热奶茶", "走回来半路差点被风吹乱头发"),
        ("在阳台上扒着栏杆看街景", "楼下大叔拎着鸟笼走过去"),
    )),
    (11.0, 13.5, "noon", "中午", (
        ("中午随便吃了点", "剩饭加了个蛋，也挺香"),
        ("在茶餐厅坐了半个钟", "隔壁桌在讲六合彩，听不懂"),
        ("吃完犯困", "靠着椅背眯了一会儿"),
        ("去便利店买了瓶水", "收银台前排了三个人"),
        ("把碗洗了", "水有点凉"),
        ("翻了翻手机", "没什么要紧的，又放下了"),
        ("盛了一大碗白米饭配炒青菜", "吃得干干净净"),
        ("中午太阳晒得阳台上暖烘烘的", "差点站在那儿打瞌睡"),
        ("点了个烧腊饭", "多要了半勺葱油拌饭"),
        ("趴在桌上歇了一会儿", "脑袋里空空的什么都没想"),
        ("切了个苹果啃", "汁水溅到手指上黏糊糊的"),
        ("在客厅溜达了两圈消食", "顺手把散着的拖鞋摆齐"),
    )),
    (13.5, 17.0, "afternoon", "下午", (
        ("下午没什么事", "把窗帘拉开，屋里亮了一点"),
        ("想起一点以前的事", "当时没在意的一句话，现在想想挺有意思"),
        ("去街市买了点菜", "老板多塞了两根葱"),
        ("在楼下坐了一会儿", "看几只猫在台阶上晒太阳"),
        ("把冰箱翻了一遍", "找出一盒快过期的酸奶，喝了"),
        ("睡了个短觉", "醒来屋里已经暗了一半"),
        ("窝在椅子里刷了一会儿视频", "笑完发现腿都有点麻"),
        ("下楼拿了个小包裹", "顺便吹了会儿海风"),
        ("用热水泡了杯乌龙茶", "茶叶慢慢散开看着挺解压"),
        ("突然很想吃热乎的鸡蛋仔", "下楼转了一圈买回来边走边吃"),
        ("把柜子里的零食理了一遍", "居然翻出半包忘了吃的薯片"),
        ("靠在窗边看云挪来挪去", "一个钟不知不觉就过去了"),
    )),
    (17.0, 20.0, "evening", "傍晚", (
        ("天开始暗", "街上的灯一盏一盏亮"),
        ("做了饭", "锅盖一掀，整间屋都是热气"),
        ("下楼走了走", "巷口那家烧味店在斩料，声音很脆"),
        ("等电梯等了很久", "电梯里有人抱着一袋菜"),
        ("把白天买的东西归好", "冰箱一下塞满了"),
        ("给老爸留了一碗汤", "放在锅里温着"),
        ("傍晚风里带了一点凉意", "把阳台窗户顺手拉小了半截"),
        ("厨房里飘出隔壁家炒菜的香味", "弄得自己也嘴馋起来"),
        ("开灯之后屋里一下子暖和下来", "窗外天边还剩一点橘色"),
        ("煮了点热汤面加青菜", "呼噜呼噜全喝光了"),
        ("在楼下遇到邻居家小狗散步", "尾巴摇得像螺旋桨"),
        ("天黑下来懒得出门", "抓了一把小零食窝回房间"),
    )),
    (20.0, 23.5, "night", "夜里", (
        ("洗完澡出来", "头发还滴着水"),
        ("坐在窗边看了一会儿", "对面楼还有几户亮着"),
        ("煲了锅汤", "小火炖着，屋里一直是那个味道"),
        ("看了会儿电视", "没看进去，一直在想别的"),
        ("量了下身高", "还是一米五五，一点没长"),
        ("听见雨点打在空调外机上", "一阵一阵的"),
        ("窝在床上抱着被子滚了两圈", "尾巴尖翘起来晃啊晃"),
        ("夜里肚子突然有点咕噜叫", "在厨房和被窝之间挣扎了三分钟"),
        ("关了大灯只留一盏小台灯", "屋里影子拉得长长的"),
        ("戴着耳机听了几首老歌", "听着听着人就静下来"),
        ("擦完润唇膏趴在枕头上发呆", "思考明天要不要早起"),
        ("翻出以前的旧照片看了两眼", "自己莫名其妙傻笑了一下"),
    )),
    (23.5, 26.0, "late", "睡前", (
        ("准备睡了", "把灯关到只留一盏小的"),
        ("把手机调成静音", "屏幕上还有几条没回"),
        ("躺下之后又想起一件事", "想着想着就睡着了"),
        ("窗外安静下来", "只有远处偶尔过一辆车"),
        ("把明天的闹钟定了", "比今天早十分钟"),
        ("翻了个身", "被子被压出一道褶子"),
        ("把空调温度调高了一度", "缩进被窝只露半个脑袋"),
        ("睡前偷偷喝了一小口温水", "明天可不能水肿"),
        ("半梦半醒听见楼下风声", "裹紧被子继续迷糊"),
        ("把散在床头的耳机线绕好", "眼睛已经快睁不开了"),
        ("在黑暗里伸了个长长的懒腰", "脚趾头都绷直了"),
        ("眼皮直打架", "再刷最后两分钟手机就真的睡"),
    )),
)

# 读到资讯之后的反应：只允许「想法」，不允许顺势编外部行动
_READ_REACTIONS = (
    "看完想了想，跟我们这儿的过日子方式不太一样",
    "没什么用，但记住了一个说法",
    "里面有个细节我记住了",
    "有点像以前碰过的事",
    "有点意思，不过跟我关系不大",
    "看着像另一个世界的事",
)

# 按类别补一句设施内的回响；没有匹配就只用通用反应
_READ_ECHO = {
    "weather": ("外面真在下雨", "难怪早上那么闷"),
    "weather_hot": ("外面热得离谱", "下午索性没出门"),
    "food": ("冰箱里好像也有一盒", "等下就去吃掉"),
    "tech": ("手机上正好刷到过类似的", "顺手对比了一下"),
    "news": ("离我挺远的事", "但还是想了想"),
}

# 少量"身体经历"版本：只有食物这一类、而且只在一部分日子出现。
# 为什么需要它：如果她的生活线里永远没有"尝过/吃过"的记录，那她说起这类事时
# 会被守卫一律判成无据（这是对的），但她就永远只能旁观别人吃 —— 那不像人。
# 所以让生活线**真的记下来**：有人带了同类的东西进来，分了一点给她。
# 记过之后她才说得出，也才查得到这条经历的来路（derived_from 指向那篇资讯）。
_READ_EMBODIED = {
    "food": ("冰箱里正好有一盒同款", "拆开尝了一口，还行"),
}

_MAX_SUMMARY = 120


def _tz():
    try:
        return ZoneInfo(home_context.timezone_name())
    except Exception:
        return ZoneInfo("Asia/Hong_Kong")


def _day_key(moment):
    return moment.strftime("%Y-%m-%d")


def _pick(items, seed):
    """确定性挑选：同一 (日期, 时段, 种子) 永远得到同一条，便于回放。"""
    if not items:
        return None
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return items[int(digest[:8], 16) % len(items)]


def _pick_not(items, day_start, beat_id, seed):
    """挑一条，保证和「昨天同一时段」不是同一条。

    纯哈希会让同一句话每六天在同一时段复现，而人不会把昨天的话原样再说一遍。
    这里改成「按天推进 + 步长与池长互质」：相邻两天必然落在不同位置，
    而且仍然完全确定性（同样的日期与种子永远得到同样的结果，可回放）。

    若池长与步长不互质（以后有人加了别的池），退回按哈希挑 —— 宁可偶尔重复，
    也不要让索引在少数几项里打转。
    """
    if not items:
        return None
    total = len(items)
    step = 5
    ordinal = day_start.toordinal()
    offset = int(hashlib.sha256(("%s|%s" % (beat_id, seed or "qingyi")).encode()).hexdigest()[:8], 16)
    if total > 1 and _gcd(step, total) == 1:
        return items[(ordinal * step + offset) % total]
    return items[offset % total]


def _gcd(a, b):
    while b:
        a, b = b, a % b
    return a


def _beat_start(day, start_hour):
    base = datetime(day.year, day.month, day.day, tzinfo=_tz())
    return base + timedelta(hours=float(start_hour))


def _category(topic_text):
    body = str(topic_text or "")
    if any(word in body for word in ("天气", "气温", "下雨", "台风", "湿度", "酷热", "寒")):
        return "weather_hot" if any(w in body for w in ("热", "酷", "高温")) else "weather"
    if any(word in body for word in ("吃", "食", "餐厅", "咖啡", "奶茶", "面包", "菜",
                                     "酸奶", "甜点", "零食", "小吃", "火锅", "汤", "酒", "茶")):
        return "food"
    if any(word in body for word in ("模型", "芯片", "服务", "代码", "系统", "数据", "AI")):
        return "tech"
    return "news"


def _reading_life(beat_id, at, source, seed):
    """把一条检索结果合理化进她的一天。

    允许：她读到、她想了、她记住了一个说法。
    不允许：她去买、她去吃、她走到街上 —— 这些词由 home_context 兜底校验。
    """
    topic = str(source.get("topic") or source.get("title") or "").strip()
    if not topic:
        return None
    category = _category(topic)
    lead = "读到一条讲%s的" % topic[:18]
    reaction = _pick(_READ_REACTIONS, seed + "|reaction")
    # 食物类：约一半的日子会长出「真的尝了一口」这一条。
    # 这是她自己的生活记录，落账后才有资格在对话里说；不是让模型临场编。
    if category in _READ_EMBODIED and _pick([0, 1], seed + "|embodied") == 1:
        act, sensory = _READ_EMBODIED[category]
        # 这一版只留「她做了什么」，不加评论 —— 生活记录本来就该短。
        text = lead + "。" + act + "，" + sensory
        kind = "reading_embodied"
    else:
        text = lead + "，" + reaction
        echo = _READ_ECHO.get(category)
        if echo:
            text = text + "。" + echo[1]
        kind = "reading"
    return {
        "beat": beat_id + ":read",
        "at": at,
        "kind": kind,
        "text": text[:_MAX_SUMMARY],
        "derived_from": [str(source.get("ref") or "")] if source.get("ref") else [],
        "source_topic": topic[:40],
        "category": category,
    }


# 群聊里听到的日常：这是她**真的看到**的东西（那天群里确实有人这么说），
# 所以可以记成「听人说起」，但不能写成她自己干了什么。
# 每条都挂 derived_from 指向真实事件，事后能查「她是从哪句得知的」。
# 只按类别命中，不引用原句、不带昵称——别把群友的私事复制进她的档案。
_GROUP_CUES = (
    (("加班", "下班", "工时", "开会", "赶工"),
     ("群里有人在说加班", "听着就替他们累")),
    (("下雨", "落雨", "台风", "打雷", "湿"),
     ("群里在说天气", "难怪今天这么闷")),
    (("吃饭", "午饭", "晚饭", "外卖", "宵夜", "食饭"),
     ("群里在聊吃什么", "听得我也饿了")),
    (("地铁", "巴士", "塞车", "搭车", "打车", "堵"),
     ("群里在说路上堵", "还好我今天不用赶")),
)


def group_heard(day_date, limit=2000):
    """那天群里/私聊里，有没有说到某类日常。返回 (文案, [事件 id]) 或 None。

    limit 给得大是有原因的：一开始只取 40 条且没排序，11-08 有 708 条消息、
    其中 11 条命中，却被采样漏掉了 —— 那天就白瞎了一条能连到群里的记录。
    走的是 (kind, ts) 复合索引，一天的按需扫描是毫秒级，不必省这一下。
    """
    import json as _json
    start, end = day_bounds(day_date)
    rows = _query("SELECT id,payload FROM event WHERE kind IN "
                  "('group_message','private_message') AND ts>=? AND ts<? "
                  "ORDER BY ts DESC LIMIT ?",
                  (start, end, int(limit)))
    if not rows:
        return None
    hits = {}
    for row in rows:
        try:
            text = str((_json.loads(row["payload"] or "{}") or {}).get("text") or "")
        except Exception:
            continue
        if not text:
            continue
        for cues, line in _GROUP_CUES:
            if any(cue in text for cue in cues):
                hits.setdefault(line, []).append(row["id"])
    if not hits:
        return None
    # 按 _GROUP_CUES 的先后取第一个命中的类别，而不是「命中条数最多」：
    # 按条数取会让「困」这种一天能命中几十次的泛词压倒一切 —— 实测 9 天里
    # 6 天都成了「群里有人喊困」。排在前面的是更能说明今天发生了什么的类别。
    for _cues, line in _GROUP_CUES:
        if line in hits:
            return "%s，%s" % line, hits[line][:6]
    return None


def generate_day(day=None, *, now=None, sources=(), interactions=0, seed="", backfill=False):
    """生成某一天**已经过完的那部分**动线。

    只生成已经过去的时段 —— 不写「今晚打算做什么」，那是计划不是经历。
    返回 list[dict]，每条含 beat/at/kind/text/place/derived_from。

    backfill=True 是补写历史用的：同样只出常规时段与互动次数，
    但每条会带上 backfilled 标记，事后能和「当天记的」分开。
    """
    tz = _tz()
    now = now or datetime.now(tz)
    day = day or now
    if isinstance(day, datetime):
        day_date = day.astimezone(tz).date()
    else:
        day_date = day
    day_start = datetime(day_date.year, day_date.month, day_date.day, tzinfo=tz)

    lives = []
    for start_hour, end_hour, beat_id, name, pool in BEATS:
        start_dt = day_start + timedelta(hours=float(start_hour))
        end_dt = day_start + timedelta(hours=float(end_hour))
        # 判据用**开始时间**：时段过了起点就是她正在经历的状态，可以记下来；
        # 起点还没到的一律不写 —— 不把「今晚打算做什么」写成已经发生的经历。
        if start_dt > now:
            continue
        key = "%s|%s|%s" % (_day_key(day_start), beat_id, seed or "qingyi")
        activity, sensory = _pick_not(pool, day_start, beat_id, seed)
        text = "%s，%s" % (activity, sensory)
        life = {
            "beat": beat_id,
            "at": start_dt.timestamp(),
            "kind": "routine",
            "label": name,
            "text": text[:_MAX_SUMMARY],
            "place": home_context.place_for(int(hashlib.sha256(key.encode()).hexdigest()[:4], 16)),
            "derived_from": [],
        }
        if backfill:
            life["backfilled"] = True
        lives.append(life)

    # 真实检索结果：挑晚上/上午的时段挂一条，最多两条 —— 不堆砌
    if sources:
        evening = next((l for l in lives if l["beat"] == "night"), None) or \
                  next((l for l in lives if l["beat"] == "evening"), None)
        if evening:
            for index, source in enumerate(list(sources)[:2]):
                life = _reading_life("night" if index == 0 else "afternoon",
                                     evening["at"] + 60 * (index + 1), source,
                                     "%s|read|%d" % (_day_key(day_start), index))
                if life:
                    lives.append(life)

    # 真实互动量：有人找过她，就是她这一天真实发生的事
    if interactions and lives:
        tail = lives[-1]
        life = {
            "beat": "interaction",
            "at": tail["at"] + 600,
            "kind": "interaction",
            "text": _interaction_text(interactions),
            "place": "自己的房间",
            "derived_from": [],
        }
        if backfill:
            life["backfilled"] = True
        lives.append(life)

    # 群里听到的日常：那天确实有人这么说过，她才记成「听人说起」。
    # 这是她与外面世界唯一一条有据的连线，也让她的日子不只是自言自语。
    try:
        heard = group_heard(day_date)
    except Exception:
        heard = None
    if heard and lives:
        text, refs = heard
        anchor = next((l for l in lives if l["beat"] == "night"), None) or lives[-1]
        life = {
            "beat": "heard",
            "at": anchor["at"] + 300,
            "kind": "heard",
            "text": text,
            "place": "自己的房间",
            "derived_from": list(refs or []),
        }
        if backfill:
            life["backfilled"] = True
        lives.append(life)
    return lives


# 互动量只按「热闹程度」说，不报条数。
# 生产现场（11-17）她说过「今天有人来找我说了 232 次话」——
# 没有人这样讲自己的日子，那是在念统计报表。留着数字还容易让她
# 在聊天里问「你今天说了 232 次话」这种怪话。
_INTERACTION_BUCKETS = (
    (10, ("今天没什么人找我说话", "今天挺安静的，没几个人来")),
    (60, ("今天有几个人来找我说话", "今天断断续续有人找我")),
    (200, ("今天不少人找我说话", "今天来跟我说话的人不少")),
    (500, ("今天挺热闹，一直有人找我说话", "今天消息没怎么停过")),
    (10 ** 9, ("今天从早到晚都有人找我", "今天特别热闹，消息一直响")),
)


def _interaction_text(count):
    n = int(count or 0)
    if n <= 0:
        return ""
    for limit, choices in _INTERACTION_BUCKETS:
        if n < limit:
            # 同一档里也换着说，别每天一句一模一样的
            return choices[n % len(choices)]
    return _INTERACTION_BUCKETS[-1][1][0]


def _clean(life):
    """逐条校验居所边界；越界的那条直接丢弃，不写进经历。"""
    text = str(life.get("text") or "")
    if not text:
        return None
    if home_context.out_of_bounds(text):
        print("[生活线] 丢弃越界生活片段: " + text[:40], flush=True)
        return None
    return life


def _query(sql, params=()):
    """只读查询：复用单一写入者的连接，用完即关（否则会漏 sqlite 连接）。"""
    try:
        import self_model
        conn = self_model._db()
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()
    except Exception:
        return []


def _txn(sql, params=()):
    """写事务：单一写入者的连接 + 显式提交 + 关闭。"""
    try:
        import self_model
        conn = self_model._db()
        try:
            conn.execute(sql, params)
            conn.commit()
            return True
        finally:
            conn.close()
    except Exception:
        return False


def _already_recorded(dedupe):
    """这条生活事件是否已经落过账。用于让 record() 真正幂等。"""
    return bool(_query("SELECT id FROM event WHERE dedupe=? LIMIT 1", (dedupe,)))


def record(lives, *, day=None):
    """把生活线写进认知账本。幂等：同一天同一时段重复调用不会写第二遍。

    幂等靠 dedupe 键（event 表上的 UNIQUE 语义由写入者保证）。但 record_event
    命中 dedupe 时会静默返回已有 id，调用方分不清「新写」还是「早就有了」，
    所以这里先查一次，把返回值也说真话 —— 否则 worker 每半小时都会报
    「补写 7 条」，日志就成了假消息。
    """
    try:
        import self_model
    except Exception as exc:
        print("[生活线] 无法写入账本 " + type(exc).__name__, flush=True)
        return []

    written = []
    for life in lives or ():
        life = _clean(life)
        if not life:
            continue
        day_part = datetime.fromtimestamp(float(life["at"]), tz=_tz()).strftime("%Y-%m-%d")
        dedupe = "life:%s:%s" % (day_part, life["beat"])
        if _already_recorded(dedupe):
            continue
        try:
            eid = self_model.record_event(
                "life_event",
                ts=float(life["at"]),
                session="self:life",
                actor_qq="",
                topic_qq="",
                source=str(life.get("source") or "persona_frame"),
                visibility="private",
                payload={
                    "text": life["text"][:200],
                    "place": life.get("place", ""),
                    "beat": life.get("beat", ""),
                    "kind": life.get("kind", "routine"),
                    "derived_from": life.get("derived_from") or [],
                    "backfilled": bool(life.get("backfilled")),
                },
                dedupe=dedupe,
            )
        except Exception as exc:
            print("[生活线] 事件写入失败 " + type(exc).__name__, flush=True)
            continue
        if not eid:
            continue
        epid = ""
        try:
            epid = self_model.record_episode(life["text"], event_ids=[eid],
                                             ts=float(life["at"]), perspective="self")
        except Exception as exc:
            print("[生活线] 经历写入失败 " + type(exc).__name__, flush=True)
        written.append({"event_id": eid, "episode_id": epid, "text": life["text"],
                        "at": life["at"], "beat": life.get("beat", "")})
    return written


_LIVE_CACHE = {}


def _visible_life(life, session_id):
    if session_id is None:
        return True
    refs = life["derived_from"]
    if not refs:
        return life["kind"] in ("routine", "interaction", "ambient_weather", "ambient_local")
    if not isinstance(refs, (list, tuple)):
        return False
    import self_model
    from conversation_state import normalize_session
    session = normalize_session(session_id)
    for ref in refs:
        source = self_model.get_event(ref)
        if not source or not self_model.evidence_valid("event", ref):
            return False
        if source["visibility"] != "public" and (
            not session or normalize_session(source["session"]) != session
        ):
            return False
    return True


def recent_lives(limit=8, *, days=None, ttl=60, session_id=None):
    """读回最近的生活事件（只读）。用于 prompt 注入与测试。

    热路径保护：每轮回复都会问一次「她今天做了什么」。event 表在生产上已经有
    八千多行，`WHERE kind=? ORDER BY ts DESC` 没有索引，每轮都扫一遍会吃掉首气泡
    预算。这里按 (数据目录, 条数, 窗口) 缓存 60 秒 —— 生活线本来就是半小时粒度，
    一分钟的滞后不影响任何判断。
    """
    limit = max(0, int(limit))
    scan_limit = limit if session_id is None else max(0, limit * 4)
    key = (os.getenv("DATA_DIR", ""), scan_limit, days)
    now = time.time()
    hit = _LIVE_CACHE.get(key)
    if hit and (now - hit[0]) < ttl:
        return [life for life in hit[1] if _visible_life(life, session_id)][:limit]
    rows = _query("SELECT id,ts,payload FROM event WHERE kind='life_event' "
                  "ORDER BY ts DESC LIMIT ?", (scan_limit,))
    import json
    out = []
    for row in rows:
        try:
            payload = json.loads(row["payload"] or "{}")
        except Exception:
            payload = {}
        text = str(payload.get("text") or "")
        if not text:
            continue
        moment = datetime.fromtimestamp(float(row["ts"]), tz=_tz())
        if days is not None:
            if (datetime.now(_tz()) - moment) > timedelta(days=float(days)):
                continue
        out.append({
            "event_id": row["id"],
            "at": float(row["ts"]),
            "clock": moment.strftime("%H:%M"),
            "text": text,
            "beat": str(payload.get("beat") or ""),
            "kind": str(payload.get("kind") or ""),
            "derived_from": payload.get("derived_from") or [],
        })
    _LIVE_CACHE[key] = (now, out)
    return [life for life in out if _visible_life(life, session_id)][:limit]


def lives_between(start_ts, end_ts, limit=40):
    """取某个时间窗内的生活记录（只读，走 idx_event_ts）。

    按日期召回要用它，不能再用 recent_lives 的「最近 N 条」——
    一个月后问「那天你在干嘛」，最近 N 条里根本没有那天。
    """
    import json as _json
    rows = _query("SELECT id,ts,payload FROM event WHERE kind='life_event' "
                  "AND ts>=? AND ts<? ORDER BY ts ASC LIMIT ?",
                  (float(start_ts), float(end_ts), int(limit)))
    out = []
    for row in rows:
        try:
            payload = _json.loads(row["payload"] or "{}")
        except Exception:
            payload = {}
        text = str(payload.get("text") or "")
        if not text:
            continue
        moment = datetime.fromtimestamp(float(row["ts"]), tz=_tz())
        out.append({
            "event_id": row["id"],
            "at": float(row["ts"]),
            "clock": moment.strftime("%H:%M"),
            "day": moment.strftime("%m-%d"),
            "text": text,
            "beat": str(payload.get("beat") or ""),
            "kind": str(payload.get("kind") or "routine"),
            "derived_from": payload.get("derived_from") or [],
        })
    return out


def day_bounds(day_date):
    """本地日界 → (start_ts, end_ts)。"""
    start = datetime(day_date.year, day_date.month, day_date.day, tzinfo=_tz())
    return start.timestamp(), (start + timedelta(days=1)).timestamp()


def day_lives(day_date, limit=40):
    """某一天（本地日界）的生活记录，按时间正序。"""
    start, end = day_bounds(day_date)
    return lives_between(start, end, limit=limit)


def day_digest(day_date, limit=40, *, include_reading=True, session_id=None):
    """某一天的动线摘要：[(HH:MM, 文本)]。没有记录就是空列表，不编。"""
    out = []
    for life in day_lives(day_date, limit=limit):
        if not _visible_life(life, session_id):
            continue
        if not include_reading and str(life.get("kind", "")).startswith("reading"):
            continue
        out.append((life["clock"], life["text"]))
    return out


def recorded_days(*, back=45):
    """最近这些天里，哪些天真有记录（用来回答「你还记得哪天」这类）。"""
    import json as _json
    now = datetime.now(_tz())
    start = (now - timedelta(days=int(back))).timestamp()
    rows = _query("SELECT ts FROM event WHERE kind='life_event' AND ts>=? "
                  "ORDER BY ts ASC", (start,))
    days = []
    for row in rows:
        try:
            day = datetime.fromtimestamp(float(row[0] if not hasattr(row, "keys") else row["ts"]),
                                         tz=_tz()).strftime("%Y-%m-%d")
        except Exception:
            continue
        if not days or days[-1] != day:
            days.append(day)
    return days


def render_block(limit=5, *, days=1, session_id=None):
    """给她看的「这一天」注入块。没有生活事件就返回空串（不硬凑）。"""
    lives = recent_lives(limit=limit, days=days, session_id=session_id)
    if not lives:
        return ""
    lives = list(reversed(lives))
    lines = ["【你这一天 · 你自己记下来的】"]
    lines.append("下面是你今天真正经过的事，可以直接把它当成你刚才在做什么来说。")
    lines.append("说的是自己的日子，不是日志：一两句话带过去就行，别逐条念。")
    lines.append("不在这条线上的事不要补；外面的事可以聊，但别说成自己去了。")
    for life in lives:
        lines.append("- %s %s" % (life["clock"], life["text"]))
    return "\n".join(lines)


def supports(limit=5, *, days=1, session_id=None):
    """给 source_envelope 的来源胶囊：她自己的生活与居住地实况观测。"""
    import source_envelope as se
    out = []
    for life in recent_lives(limit=limit, days=days, session_id=session_id):
        if life.get("kind") in ("ambient_weather", "ambient_local"):
            out.append(se.support(
                "life:" + life["event_id"], "observed",
                allows=("external_fact", "opinion"),
                text=life["text"],
                ts=life["at"],
                derived_from=life.get("derived_from") or (),
            ))
        else:
            out.append(se.support(
                "life:" + life["event_id"], "persona_frame",
                allows=("embodied_experience", "opinion"),
                text=life["text"],
                ts=life["at"],
                derived_from=life.get("derived_from") or (),
            ))
    return out


_HASHY = re.compile(r"^[0-9a-fA-F]{6,}$")
_TOKENISH = re.compile(r"^[0-9a-zA-Z_\-:\.]{20,}$")
# 各种平台/内部标识：BV 号、av 号、本地事件 ID、提案 ID……
_ID_PREFIX = re.compile(r"^(BV|av|evt_|per_|act[-_]|kb:|epi_|gid)", re.IGNORECASE)


def readable_topic(text):
    """这个「话题」能不能当人话说出来。

    tool_result 的 ref 字段并不总是人话，线上踩过两次：
      · 天气工具存的是城市名的 sha → 「读到一条讲 d47197e042d567 的」
      · B 站工具存的是 BV 号    → 「读到一条讲 BV1KgsP6JEKn 的」
    她把这些念出来就是故障。判据收紧成：**必须含中文**才算话题；纯英文只在
    像自然短语（带空格且足够长）时才接受，ID 前缀一律拒绝。
    宁可这一天不写阅读线，也不能往她的记忆里塞标识符。
    """
    body = str(text or "").strip()
    if len(body) < 2:
        return False
    if _HASHY.match(body) or _TOKENISH.match(body) or _ID_PREFIX.match(body):
        return False
    if re.search(r"[\u4e00-\u9fff]", body):
        return True
    return bool(re.search(r"\s", body) and len(body) >= 8)


def sources_from_recent_tools(days=1, limit=2):
    """把她最近真的查过的条目当作生活线的原料。

    这是「读到资讯 → 合理化成自己的生活片段」的入口：只取**真实发生过的**
    检索回执（tool_result），不凭空造话题。取不到就返回空，那一天就不写阅读线。
    """
    cutoff = time.time() - 86400 * float(days)
    rows = _query("SELECT id,ts,payload FROM event WHERE kind='tool_result' AND ts>=? "
                  "ORDER BY ts DESC LIMIT 40", (cutoff,))
    import json
    out, seen = [], set()
    for row in rows:
        try:
            payload = json.loads(row["payload"] or "{}")
        except Exception:
            continue
        if payload.get("ok") is False:
            continue                      # 查失败的不能当素材，否则就是编
        topic = str(payload.get("ref") or payload.get("tool") or "").strip()
        if not readable_topic(topic) or topic in seen:
            continue
        seen.add(topic)
        out.append({"ref": row["id"], "topic": topic[:40]})
        if len(out) >= max(1, int(limit)):
            break
    return out


def interactions_today(now=None):
    """今天真的有多少人来找她说过话（真实观测，不是估算）。"""
    tz = _tz()
    now = now or datetime.now(tz)
    start = datetime(now.year, now.month, now.day, tzinfo=tz).timestamp()
    rows = _query("SELECT COUNT(*) FROM event WHERE kind IN "
                  "('group_message','private_message') AND ts>=?", (start,))
    return int(rows[0][0]) if rows else 0


_AMBIENT_WEATHER_TTL = float(os.getenv("HOME_WEATHER_TTL", str(3 * 3600)))
_AMBIENT_LOCAL_TTL = float(os.getenv("HOME_LOCAL_TTL", str(6 * 3600)))


def _ambient_file():
    root = os.getenv("DATA_DIR", "./data")
    return os.path.join(root, "life_ambient.json")


def load_ambient():
    """读取居住地（香港）每日环境实况缓存。"""
    import json
    path = _ambient_file()
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f) or {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_ambient(data):
    """原子保存每日环境实况缓存。"""
    import json
    path = _ambient_file()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except Exception:
            pass
        return False


def _format_hk_weather_summary(w):
    if not isinstance(w, dict):
        return ""
    parts = []
    temp = w.get("now_temp")
    hum = w.get("humidity")
    desc = str(w.get("desc") or "").strip()
    if temp is not None:
        head = "%s现在约 %s°C" % (w.get("city") or "香港", temp)
        if desc:
            head += "，%s" % desc
        parts.append(head)
    elif desc:
        parts.append("%s%s" % (w.get("city") or "香港", desc))
    if hum is not None:
        parts.append("湿度约 %s%%" % hum)
    if w.get("today_min") is not None and w.get("today_max") is not None:
        parts.append("今日 %s~%s°C" % (w["today_min"], w["today_max"]))
    rain_mm = float(w.get("rain_mm") or 0.0)
    if rain_mm > 0:
        parts.append("部分地区有雨（约 %.1f mm）" % rain_mm)
    elif w.get("rain_chance"):
        parts.append("降雨概率约 %s%%" % w["rain_chance"])
    fc = str(w.get("forecast") or "").strip()
    if fc:
        parts.append(fc[:90])
    return "，".join(parts)[:180]


async def fetch_hk_weather():
    """获取香港实时天气与预测：优先香港天文台开放数据，失败退回 wttr.in。"""
    if home_context.home_city() not in ("香港", "Hong Kong"):
        from local_weather import get
        weather = await get(home_context.home_city())
        if weather:
            return {**weather, "summary": _format_hk_weather_summary({**weather, "forecast": ""})}
        return weather
    import httpx
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            r_cur = await client.get(
                "https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=rhrread&lang=sc"
            )
            r_flw = await client.get(
                "https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=flw&lang=sc"
            )
        if r_cur.status_code == 200:
            cur = r_cur.json() or {}
            flw = (r_flw.json() or {}) if r_flw.status_code == 200 else {}
            temps = ((cur.get("temperature") or {}).get("data")) or []
            t_entry = next((x for x in temps if x.get("place") == "香港天文台"), None) or (temps[0] if temps else {})
            hums = ((cur.get("humidity") or {}).get("data")) or []
            h_entry = hums[0] if hums else {}
            rains = ((cur.get("rainfall") or {}).get("data")) or []
            rain_mm = 0.0
            for r in rains:
                try:
                    rain_mm = max(rain_mm, float(r.get("max") or 0.0))
                except Exception:
                    pass
            warnings = [str(w).strip() for w in (cur.get("warningMessage") or []) if str(w or "").strip()]
            tc_info = str(flw.get("tcInfo") or "").strip()
            if tc_info:
                warnings.append(tc_info)
            fire = str(flw.get("fireDangerWarning") or "").strip()
            if fire:
                warnings.append(fire)
            out = {
                "city": home_context.home_city(),
                "now_temp": t_entry.get("value"),
                "humidity": h_entry.get("value"),
                "desc": "部分地区有雨" if rain_mm > 0 else "",
                "rain_mm": rain_mm,
                "forecast": str(flw.get("forecastDesc") or "").strip(),
                "outlook": str(flw.get("outlook") or "").strip(),
                "warnings": warnings[:4],
                "source": "hko",
            }
            out["summary"] = _format_hk_weather_summary(out)
            if out["now_temp"] is not None or out["forecast"]:
                return out
    except Exception as exc:
        print("[生活线] 香港天文台天气获取失败 " + type(exc).__name__, flush=True)

    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            r = await client.get(
                "https://wttr.in/Hong+Kong?format=j1",
                headers={"User-Agent": "curl/8.0"},
            )
        if r.status_code == 200:
            d = r.json() or {}
            cur = (d.get("current_condition") or [{}])[0]
            today = (d.get("weather") or [{}])[0]
            desc = ""
            try:
                desc = (cur.get("weatherDesc") or [{}])[0].get("value") or ""
            except Exception:
                pass
            rain_chance = 0
            for h in (today.get("hourly") or []):
                try:
                    rain_chance = max(rain_chance, int(h.get("chanceofrain") or 0))
                except Exception:
                    pass
            out = {
                "city": home_context.home_city(),
                "now_temp": cur.get("temp_C"),
                "humidity": cur.get("humidity"),
                "desc": desc,
                "today_min": today.get("mintempC"),
                "today_max": today.get("maxtempC"),
                "rain_chance": rain_chance,
                "rain_mm": 0.0,
                "forecast": "",
                "outlook": "",
                "warnings": [],
                "source": "wttr.in",
            }
            out["summary"] = _format_hk_weather_summary(out)
            if out["now_temp"] is not None:
                return out
    except Exception as exc:
        print("[生活线] wttr 香港天气获取失败 " + type(exc).__name__, flush=True)
    return None


def _sanitize_local_line(text):
    line = re.sub(r"\s+", " ", str(text or "")).strip()
    if not line:
        return ""
    for w in home_context.out_of_bounds(line):
        line = line.replace(w, "")
    line = line.strip("：:，,。 ")
    if not readable_topic(line):
        return ""
    return line[:78]


_HK_LOCAL_KEYWORDS = (
    "香港", "港岛", "九龙", "新界", "维港", "港铁", "天文台", "离岸",
    "东铁", "屯马", "旺角", "尖沙咀", "铜锣湾", "中环", "沙田", "荃湾",
    "天晴", "多云", "骤雨", "台风", "雷暴", "季候风",
)


async def fetch_hk_local_events(weather=None):
    """收集少量香港本地当日动向与天气提醒，作为她的生活底色。"""
    items = []
    if isinstance(weather, dict):
        for w in (weather.get("warnings") or [])[:2]:
            clean = _sanitize_local_line("香港气象提醒：" + str(w))
            if clean and clean not in items:
                items.append(clean)
        fc = _sanitize_local_line(weather.get("outlook") or "")
        if fc and len(items) < 2:
            items.append("未来一两日走势：" + fc)
    try:
        import web_search
        today_str = datetime.now(_tz()).strftime("%Y-%m-%d")
        sr = await web_search.search("香港 今日 本地 社区 交通 %s" % today_str, limit=4)
        for row in (sr.get("results") or []):
            title = str(row.get("title") or "").strip()
            snippet = str(row.get("snippet") or "").strip()
            raw = title or snippet
            if not any(kw in raw for kw in _HK_LOCAL_KEYWORDS):
                continue
            combined = _sanitize_local_line(raw)
            if combined and combined not in items:
                items.append(combined)
            if len(items) >= 3:
                break
    except Exception:
        pass
    return items[:3]


def _ambient_period(now_dt):
    h = int(now_dt.hour)
    if h < 12:
        return "am"
    if h < 18:
        return "pm"
    return "eve"


async def refresh_ambient(force=False):
    """刷新香港每日实况天气与本地动态，并沉淀为今天的生活线索。"""
    if not home_context.enabled():
        return {}
    if os.getenv("LIFE_AMBIENT_ENABLED", "1").strip().lower() in ("0", "false", "no", ""):
        return {}
    if not force and os.getenv("QQ_DRY_RUN", "0").strip() == "1":
        return {}

    tz = _tz()
    now_dt = datetime.now(tz)
    now_ts = now_dt.timestamp()
    today = _day_key(now_dt)
    period = _ambient_period(now_dt)
    data = load_ambient()
    same_day = str(data.get("day") or "") == today
    updated = False

    weather = data.get("weather") if same_day else None
    w_ts = float(data.get("weather_ts") or 0.0) if same_day else 0.0
    if force or not weather or (now_ts - w_ts) >= _AMBIENT_WEATHER_TTL:
        fetched = await fetch_hk_weather()
        if fetched:
            weather = fetched
            data["day"] = today
            data["city"] = home_context.home_city()
            data["weather"] = fetched
            data["weather_ts"] = now_ts
            updated = True
            summary = str(fetched.get("summary") or "").strip()
            if summary:
                record([{
                    "beat": "ambient_weather:" + period,
                    "at": now_ts,
                    "kind": "ambient_weather",
                    "source": "observed",
                    "text": summary[:_MAX_SUMMARY],
                    "place": home_context.home_city(),
                    "derived_from": [],
                }])

    local_events = data.get("local_events") if same_day else None
    l_ts = float(data.get("local_ts") or 0.0) if same_day else 0.0
    if force or local_events is None or (now_ts - l_ts) >= _AMBIENT_LOCAL_TTL:
        evts = await fetch_hk_local_events(weather)
        data["day"] = today
        data["city"] = home_context.home_city()
        data["local_events"] = evts
        data["local_ts"] = now_ts
        updated = True
        if evts:
            record([{
                "beat": "ambient_local:" + period,
                "at": now_ts,
                "kind": "ambient_local",
                "source": "observed",
                "text": ("今日香港本地动向：" + "；".join(evts[:2]))[:_MAX_SUMMARY],
                "place": home_context.home_city(),
                "derived_from": [],
            }])

    if updated:
        save_ambient(data)
        w_sum = str((data.get("weather") or {}).get("summary") or "")[:48]
        print("[生活线] 已刷新香港环境实况: %s (本地 %d 条)"
              % (w_sum or "无天气", len(data.get("local_events") or [])), flush=True)
    return data


def get_ambient_weather(max_age=None):
    """取今天（未过期）的居住地实时天气缓存；过期或没有返回 None。"""
    if not home_context.enabled():
        return None
    ttl = float(max_age if max_age is not None else max(_AMBIENT_WEATHER_TTL * 1.5, 4 * 3600))
    data = load_ambient()
    today = _day_key(datetime.now(_tz()))
    if str(data.get("day") or "") != today:
        return None
    weather = data.get("weather")
    if not isinstance(weather, dict) or not weather.get("summary"):
        return None
    if weather.get("city") != home_context.home_city() or (
            weather.get("source") == "hko" and home_context.home_city() not in ("香港", "Hong Kong")):
        return None
    age = time.time() - float(data.get("weather_ts") or 0.0)
    if age > ttl:
        return None
    return weather


def get_ambient_local(max_age=18 * 3600):
    """取今天（未过期）的香港本地日常动态列表。"""
    if not home_context.enabled():
        return []
    data = load_ambient()
    today = _day_key(datetime.now(_tz()))
    if str(data.get("day") or "") != today:
        return []
    age = time.time() - float(data.get("local_ts") or 0.0)
    if age > float(max_age):
        return []
    evts = data.get("local_events") or []
    return [str(x).strip() for x in evts if str(x or "").strip()]


_HOME_LOC_RE = re.compile(r"你那(?:边|儿)?|你这(?:边|儿)?|你家|家里|楼下|附近|香港|港岛|九龙|新界|屋企")
_HOME_TOPIC_RE = re.compile(
    r"天气|气温|冷不冷|热不热|下雨|落雨|潮不潮|闷不闷|刮风|台风|带伞|几度|多少度"
    r"|啥事|什么事|发生|热闹|动态|动静|情况|近况|怎么样|咋样"
)
_EXPLICIT_WEB_RE = re.compile(r"搜一下|搜索|百度|google|谷歌|查资料")


def asks_about_home_ambient(text, home_city=None):
    """判断对方是不是在问她住处（香港）的天气、周边或今日本地动向。"""
    t = str(text or "").strip()
    if not t or _EXPLICIT_WEB_RE.search(t):
        return False
    return bool(_HOME_LOC_RE.search(t) and _HOME_TOPIC_RE.search(t))


def render_ambient_weather_block(weather, local_events=None):
    """把今天已知的香港真实天气注入 prompt，让她像日常说话一样直接回答。"""
    if not isinstance(weather, dict):
        return ""
    lines = ["【你住的地方（%s）今天的真实天气 · 你今天本来就知道，不是临时去查的】" % (weather.get("city") or "香港")]
    summary = str(weather.get("summary") or "").strip()
    if summary:
        lines.append("- 今日天气实况：" + summary)
    for w in (weather.get("warnings") or [])[:2]:
        lines.append("- 天气/气象提示：" + str(w))
    for ev in (local_events or [])[:2]:
        if any(k in ev for k in ("雨", "风", "湿", "温", "气象", "港", "街")):
            lines.append("- 周边本地参考：" + ev)
    lines.append("直接用你自己的口气自然回答（比如窗外体感、冷不冷、要不要带伞），不许说「查一下」「稍等」「刚搜到」，也不许编没给出的具体数字。")
    return "\n".join(lines)


def render_ambient_block(*, include_weather=True, include_local=True, include_today_lives=False, session_id=None):
    """汇总她今天已知的香港天气、周边本地动态与今日动线（按需用于回答相关询问）。"""
    parts = []
    if include_weather:
        w = get_ambient_weather()
        if w and w.get("summary"):
            parts.append("- 居住地（%s）天气：%s" % (w.get("city") or "香港", w["summary"]))
    if include_local:
        for ev in get_ambient_local()[:3]:
            parts.append("- 今日香港本地动向：" + ev)
    if include_today_lives:
        try:
            digest = day_digest(datetime.now(_tz()).date(), limit=6, include_reading=False, session_id=session_id)
            for clock, body in digest[-3:]:
                parts.append("- 你自己今天 %s 的日常：%s" % (clock, body))
        except Exception:
            pass
    if not parts:
        return ""
    header = "【你居住地（香港）今天的环境与本地近况 · 你本来就知道】"
    tail = "这些是你日常已经知道的事情；对方没问到就不用主动硬塞，问到了直接自然答出来，不许说「我查一下」「稍等」。"
    return "\n".join([header] + parts + [tail])


_BEAT_BOUNDS = {beat_id: (float(start_h), float(end_h), name)
                for start_h, end_h, beat_id, name, _pool in BEATS}


def current_beat_id(now=None):
    """Return `(beat_id, label)` for the Hong Kong wall-clock hour at `now`."""
    moment = now if isinstance(now, datetime) else (
        datetime.fromtimestamp(float(now), tz=_tz()) if now is not None else datetime.now(_tz())
    )
    h = moment.hour + moment.minute / 60.0
    if h < 5.5:
        h += 24.0
    for start_h, end_h, beat_id, name, _pool in BEATS:
        if start_h <= h < end_h:
            return beat_id, name
    return "late", "睡前"


def _beat_is_timely(beat_id, now_dt, max_overdue_hours=1.2):
    """Return True if `beat_id` is current or ended within `max_overdue_hours`."""
    key = str(beat_id or "").split(":", 1)[0]
    bounds = _BEAT_BOUNDS.get(key)
    if not bounds:
        return True
    start_h, end_h, _ = bounds
    h = now_dt.hour + now_dt.minute / 60.0
    if h < 5.5:
        h += 24.0
    # Active beat or recently ended within tolerance
    return (start_h <= h) and ((h - end_h) <= float(max_overdue_hours))


def _text_mismatches_hour(text, now_dt):
    """Return True if routine text explicitly names a past/mismatched time of day."""
    t = str(text or "")
    h = now_dt.hour + now_dt.minute / 60.0
    if any(w in t for w in ("清晨", "早上", "早起", "上午")) and h >= 13.0:
        return True
    if "中午" in t and (h < 10.5 or h >= 16.0):
        return True
    if "下午" in t and (h < 12.0 or h >= 18.0):
        return True
    if "傍晚" in t and (h < 16.0 or h >= 21.5):
        return True
    return False


def fresh_topic_candidates(group_id, *, now=None, used_ids=(), limit=4):
    """Pick time-appropriate, unconsumed life/ambient candidates for idle chat."""
    now_dt = now if isinstance(now, datetime) else (
        datetime.fromtimestamp(float(now), tz=_tz()) if now is not None else datetime.now(_tz())
    )
    now_ts = now_dt.timestamp()
    used = {str(x) for x in (used_ids or ()) if str(x or "").strip()}
    sid = ("group:" + str(group_id)) if group_id is not None else None
    lives = recent_lives(limit=16, days=1, session_id=sid)
    out = []
    seen_weather = False
    for life in lives:
        eid = str(life.get("event_id") or "")
        if eid and eid in used:
            continue
        kind = str(life.get("kind") or "")
        beat = str(life.get("beat") or "")
        at = float(life.get("at") or 0.0)
        text = str(life.get("text") or "")
        if kind == "interaction":
            continue
        if kind == "ambient_weather":
            if seen_weather or (now_ts - at) > 4 * 3600:
                continue
            seen_weather = True
            out.append(life)
        elif kind in ("ambient_local", "heard", "reading", "reading_embodied"):
            if (now_ts - at) <= 12 * 3600:
                out.append(life)
        elif kind == "routine":
            # Block stale beats and time-of-day mismatches, while keeping brand-new fixtures (<10m) valid
            if (now_ts - at) > 14 * 3600:
                continue
            if _text_mismatches_hour(text, now_dt):
                continue
            if _beat_is_timely(beat, now_dt, max_overdue_hours=1.2) or 0 <= (now_ts - at) <= 600:
                out.append(life)
        if len(out) >= int(limit):
            break
    return out


def render_living_snippet(session_id=None, *, now=None, max_chars=140):
    """Short 1-2 line present-moment Hong Kong life & weather feel for natural chat."""
    if not home_context.enabled():
        return ""
    now_dt = now if isinstance(now, datetime) else (
        datetime.fromtimestamp(float(now), tz=_tz()) if now is not None else datetime.now(_tz())
    )
    beat_id, label = current_beat_id(now=now_dt)
    parts = []
    try:
        w = get_ambient_weather()
        if isinstance(w, dict) and w.get("summary"):
            parts.append(str(w["summary"]).split("。", 1)[0][:48])
    except Exception:
        pass
    try:
        gid = None
        if session_id and str(session_id).startswith("group:"):
            gid = str(session_id).split(":", 1)[1]
        cands = fresh_topic_candidates(gid, now=now_dt, limit=2)
        for c in cands:
            if c.get("kind") == "routine" and c.get("text"):
                parts.append(str(c["text"])[:48])
                break
    except Exception:
        pass
    if not parts:
        return ""
    body = "；".join(parts)
    snippet = f"【此刻（{now_dt.strftime('%H:%M')} · {label}）】{body}"
    return snippet[: int(max_chars)]


def tick(*, now=None, sources=None, interactions=None):
    """补写今天已经过去的时段。worker 与测试都走这里。"""
    if not home_context.enabled():
        return []
    if sources is None:
        sources = sources_from_recent_tools()
    if interactions is None:
        interactions = interactions_today(now)
    lives = generate_day(now=now, sources=sources, interactions=interactions)
    return record(lives)


async def life_worker(ns=None, *, interval=1800):
    """后台刷新香港环境实况并补写生活线。半小时一次，纯后台运行。"""
    if not home_context.enabled():
        print("[生活线] 已关闭（LIFE_LINE_ENABLED=0）", flush=True)
        return
    import asyncio
    while True:
        try:
            await refresh_ambient()
        except Exception as exc:
            print("[生活线] 刷新香港环境失败 " + type(exc).__name__ + ": " + str(exc)[:80], flush=True)
        try:
            written = await asyncio.to_thread(tick)
            if written:
                print("[生活线] 补写 %d 条（今天）" % len(written), flush=True)
        except Exception as exc:
            print("[生活线] 本轮失败 " + type(exc).__name__ + ": " + str(exc)[:80], flush=True)
        await asyncio.sleep(max(300, int(interval)))


# ── 历史回填 ──────────────────────────────────────────────────────────────
# 线上账本能查到的最早事件是 2026-11-05，生活线到 11-17 才上线，
# 中间十几天她「没有过去」：问「十天前你干嘛了」只能答「没留记录」。
# 这一节按真实事件密度补写，但只写**站得住的两样东西**：
#   · 常规时段 —— 她住在机房，这是她的底色，不依赖任何外部事实；
#   · 互动次数 —— 当天消息条数，直接从 event 表数出来，是真的。
# 不写：读到的资讯（历史 tool_result 的 ref 全是哈希，读不出话题）、
#       任何身体经历（没有当时的来源，写出来就是编）。
# 每条带 backfilled=True，事后能一眼分出「当天记的」和「后来补的」。

def interactions_on(day_date):
    """某天有多少条真人消息（群聊 + 私聊）。"""
    start, end = day_bounds(day_date)
    rows = _query("SELECT COUNT(*) FROM event WHERE kind IN "
                  "('group_message','private_message') AND ts>=? AND ts<?",
                  (start, end))
    try:
        return int(rows[0][0]) if rows else 0
    except Exception:
        return 0


def first_event_day():
    """账本里最早有记录的那一天（本地日界）。"""
    rows = _query("SELECT MIN(ts) FROM event")
    try:
        stamp = rows[0][0] if rows else None
        if not stamp:
            return None
        return datetime.fromtimestamp(float(stamp), tz=_tz()).date()
    except Exception:
        return None


def backfill(start=None, end=None, *, dry_run=False, now=None):
    """把 [start, end] 之间缺的每一天补上，返回逐日明细。

    只补常规时段与真实互动次数；已经写过的时段按 dedupe 自动跳过，可反复跑。
    end 默认昨天 —— 今天由 worker 自己写，不在这里抢。
    """
    tz = _tz()
    today = (now or datetime.now(tz)).astimezone(tz).date()
    if end is None:
        end = today - timedelta(days=1)
    if start is None:
        start = first_event_day() or end
    if isinstance(start, datetime):
        start = start.date()
    if isinstance(end, datetime):
        end = end.date()
    if start > end:
        return []

    report = []
    day = start
    while day <= end:
        count = interactions_on(day)
        lives = generate_day(day=day, interactions=count, backfill=True)
        written = [] if dry_run else record(lives)
        report.append({
            "day": day.strftime("%Y-%m-%d"),
            "messages": count,
            "planned": len(lives),
            "written": len(written),
            "samples": [l["text"] for l in lives[:2]],
        })
        print("[回填] %s 消息%d 生成%d 写入%d" %
              (day.strftime("%Y-%m-%d"), count, len(lives), len(written)), flush=True)
        day += timedelta(days=1)
    return report


if __name__ == "__main__":
    import sys
    argv = [a for a in sys.argv[1:] if not a.startswith("-")]
    dry = "--dry-run" in sys.argv
    s = datetime.strptime(argv[0], "%Y-%m-%d").date() if len(argv) > 0 else None
    e = datetime.strptime(argv[1], "%Y-%m-%d").date() if len(argv) > 1 else None
    rows = backfill(s, e, dry_run=dry)
    total = sum(r["written"] for r in rows)
    print("完成：%d 天，写入 %d 条%s" % (len(rows), total, "（dry-run 未落库）" if dry else ""))
