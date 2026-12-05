"""Weather, summaries and explicit tool intent."""

import asyncio
import os
import random
import re
from . import history as qq_history
from . import prompting as qq_prompting
from . import settings as qq_settings


# ══════════════════════════════════════════════════════════
# 像人一点：长度分布 / 开头去重 / 情绪基线 / 记忆疲劳
# ══════════════════════════════════════════════════════════

# ── 0. 意图识别：对方是在聊天，还是在提需求 ──────────────
# 聊天可以短、可以糊弄；但提需求就得真去办事，不能用「我不知道」打发。
_I_WEATHER = re.compile(
    r"天气|气温|下雨|会不会雨|带伞|冷不冷|热不热|几度|多少度|穿什么"
    r"|晴天|阴天|台风|降温|升温|下雪|雾霾|潮不潮|晒不晒|(?:冷|热)[吗么嘛]"
)
_I_SUMMARY = re.compile(
    r"总结|汇总|梳理|整理一下|归纳|刚才(都)?聊|前面(都)?说|之前(都)?聊"
    r"|聊了什么|说了什么|讲了什么|回顾一下|复述|总结一下"
)
_I_DIVINE = re.compile(
    r"占卜|算一卦|算一算|给我算|抽个签|求签|塔罗|起.{0,2}卦|卦象|吉凶"
    r"|运势|算命|看相|预测一下|占一占"
)
# 「帮我/给我」+ 动作词 = 明确的委托，不用非得是问句
_I_CLARIFY = re.compile(
    r"(帮我|帮忙|替我|给我|能不能帮|可以帮)[^，。！？,.!?]{0,4}"
    r"(查|找|搜|写|算|做|弄|整理|翻译|讲|列|列个|看看|看下|挑|推荐|改成|换成)"
)

# 中国常见城市，用于从问句里认出「问哪个地方」
_CITIES = (
    "北京", "上海", "广州", "深圳", "重庆", "成都", "杭州", "南京", "武汉", "西安",
    "天津", "苏州", "长沙", "郑州", "青岛", "沈阳", "大连", "厦门", "福州", "昆明",
    "合肥", "济南", "哈尔滨", "长春", "石家庄", "太原", "南昌", "贵阳", "南宁",
    "兰州", "西宁", "银川", "乌鲁木齐", "拉萨", "海口", "三亚", "呼和浩特",
    "香港", "澳门", "台北",
)
# 她们常在的地方
_CITY_ALIAS = {"主城": "重庆", "山城": "重庆", "魔都": "上海", "帝都": "北京", "鹏城": "深圳"}
_WEATHER_SIDE = re.compile(r"([你我])(?:那边|这边|那里|这里|那儿|这儿|那|这|家里|家|的住处)")
_CURRENT_CITY = re.compile(r"(?:^|[，。！？,!?；;\s])我(?:现在|目前|今天|这会儿)?在\s*([^，。！？,!?；;\s]+)")


def _home_city_name():
    try:
        import home_context
        return home_context.home_city()
    except Exception:
        return "香港"


def _known_weather_city(text):
    t = str(text or "")
    names = {**dict.fromkeys((*_CITIES, _home_city_name())), **_CITY_ALIAS}
    present = [(t.index(name), -len(name), alias or name) for name, alias in names.items() if name in t]
    return min(present)[2] if present else ""


def _weather_side(text):
    for clause in re.split(r"[，。！？,!?；;\n]+", str(text or "")):
        weather = _I_WEATHER.search(clause)
        if not weather:
            continue
        subjects = list(_WEATHER_SIDE.finditer(clause[:weather.start()]))
        if subjects:
            return "bot" if subjects[-1][1] == "你" else "speaker"
    return ""


def _reported_weather_city(text):
    match = _CURRENT_CITY.search(str(text or ""))
    if not match:
        return ""
    names = {**dict.fromkeys((*_CITIES, _home_city_name())), **_CITY_ALIAS}
    name = max((name for name in names if match[1].startswith(name)), key=len, default="")
    return (names[name] or name) if name else ""


def _pick_city(text, default=None):
    """Resolve the requested location without treating a pronoun as a city."""
    t = str(text or "")
    side = _weather_side(t)
    if side == "bot":
        return _home_city_name()
    if side == "speaker":
        return _reported_weather_city(t)
    known = _known_weather_city(t)
    if known:
        return known
    t = re.sub(r"^(?:(?:今天|明天|后天|明早|现在)\s*)+", "", t.strip())
    city = re.search(r"^(?:(?:请|麻烦|帮我|给我)?(?:查询|查一下|查下|查|看看)?)\s*"
                     r"([\u4e00-\u9fff]{2,9}?)(?:市|县|区)?(?:这边|那边)?(?:今天|明天|后天|明早|现在)?(?:的)?"
                     r"(?:天气|气温|下雨)", t.strip())
    if city and not re.search(r"^(?:你|我|会不会|今天|明天|后天|现在|这里|那里|这边|那边)", city[1]):
        return city[1]
    return _home_city_name() if default is None else default


# ── 工具调用前的「先说一声」与分流 ─────────────────────
# 云端工具要 40~60 秒。直接干等，群里会以为她死了。
# 做法：先抛一句短的把人接住，算完再正经回。
_ACK_POOL = (
    "唔……我摇一摇，等一下",
    "行，让我算算",
    "别催，正抽着呢",
    "让我起个卦……稍等",
    "等着，我掐指一算",
    "这事儿得认真算，给我几十秒",
)

def _is_master(speaker_id):
    try:
        return str(speaker_id) in {str(x) for x in qq_settings.MASTER_QQ_IDS}
    except Exception:
        return False


def _tool_plan(text, speaker_id="", group_id=None, mentioned=False):
    """Classify configured tools without treating a local result as an agent call."""
    import toolkit
    tool = toolkit.pick_agent_tool(text)
    cfg = toolkit.TOOLS.get(tool) or {}
    cloud = bool(cfg and cfg.get("kind") == "agent" and
                 (not group_id or _is_master(speaker_id) or mentioned))
    return {"cloud": cloud, "tool": tool, "ack": random.choice(_ACK_POOL) if cloud else "",
            "reason": "云端工作流" if cloud else "本地执行" if cfg else "普通对话"}


def _classify_intent(text, speaker_is_master=False):
    """判断这句是聊天还是提需求。返回 (kind, info)。"""
    from . import lookup as qq_lookup

    from tool_intent import request_text, network_forbidden, local_state_query
    t = request_text(text)
    if not t or local_state_query(t):
        return "chat", {}

    explain = re.search(r"是什么|什么意思|怎么学|怎么玩|怎么用|谁发明|介绍一下|是什么意思", t)
    try:
        import toolkit
        target = toolkit.pick_agent_tool(t)
        draw = (target == "fortune" or re.search(r"抽|算|占卜|起卦|算卦|解牌|摇一摇|牌阵", t)
                or re.fullmatch(r"/?(?:塔罗|周易|运势|tarot|zhouyi)", t, re.I))
        if target in ("tarot", "zhouyi", "fortune") and draw and not explain:
            return "divine", {}
    except ImportError:
        pass

    if qq_lookup._explicit_lookup(t) and not _I_WEATHER.search(t):
        return "request", {}

    if not network_forbidden(text) and _I_WEATHER.search(t) and (qq_prompting._is_question(t) or qq_lookup._explicit_lookup(t)
            or re.search(r"(?:报|看看|看下|查|问).{0,6}(?:天气|气温)|带伞|穿什么", t)):
        return "weather", {"city": _pick_city(t), "side": _weather_side(t)}

    if not explain and re.search(r"占卜|起.{0,2}卦|算.{0,2}卦", t):
        return "divine", {}

    if _I_SUMMARY.search(t):
        return "summary", {}

    # 能落到具体工具上的，算办事
    try:
        import toolkit as _tk0
        if _tk0.pick_agent_tool(t) in ("video", "excel"):
            return "request", {}
    except Exception:
        pass

    # 明确说「帮我…」且带具体动作的，算办事
    if _I_CLARIFY.search(t) or re.match(r'(?:请)?(?:翻译|计算|算一下|列出|列个|写一|写个|改写|润色|生成代码|生成表格)', t):
        return "request", {}

    return "chat", {}


# 卦象：让她真的起一卦，而不是随口编
_HEXAGRAMS = (
    ("乾", "刚健、有成，但过刚易折"),
    ("坤", "顺、承载，宜守不宜攻"),
    ("屯", "起步难，万事开头乱，熬过去就好"),
    ("蒙", "看不清，宜问不宜猜"),
    ("需", "等待，时机未到，急也没用"),
    ("讼", "有争执，退一步比赢了强"),
    ("师", "要有人带头，孤军难成"),
    ("比", "有人可依，适合找人商量"),
    ("小畜", "小有积蓄，别急着花"),
    ("履", "如踩虎尾，小心行事没事"),
    ("泰", "通顺，此时可进"),
    ("否", "闭塞，此时宜守"),
    ("同人", "与人和同，合作有好处"),
    ("大有", "收获在望，但别得意"),
    ("谦", "谦则受益，低调为上"),
    ("豫", "有喜，但别乐过头"),
    ("随", "顺势而为"),
    ("蛊", "积弊需理，该收拾旧账了"),
    ("临", "渐入佳境"),
    ("观", "观察，别急着动"),
    ("复", "回头是岸，重新开始不晚"),
    ("无妄", "别乱来，本分就好"),
    ("大畜", "厚积待发"),
    ("颐", "养，先顾好自己"),
    ("大过", "过犹不及，太满了要收"),
    ("坎", "有险，但能过"),
    ("离", "明，看得清就没事"),
    ("咸", "有感，人心相通"),
    ("恒", "持久为上，别三天打鱼"),
    ("遁", "该退就退"),
    ("大壮", "强盛，但别恃强"),
    ("晋", "进，往前走"),
    ("明夷", "光被遮，宜藏不宜显"),
    ("家人", "家和为贵"),
    ("睽", "有分歧，别硬凑"),
    ("蹇", "难行，绕道"),
    ("解", "解开了，松口气"),
    ("损", "有失才有得"),
    ("益", "有增，值得做"),
    ("夬", "果断切割"),
    ("姤", "偶遇，慎防"),
    ("萃", "聚，宜会合"),
    ("升", "上升，稳步走"),
    ("困", "受困，熬"),
    ("井", "守本分，滋养他人"),
    ("革", "该变了"),
    ("鼎", "更新，稳"),
    ("震", "有惊，无险"),
    ("艮", "止，停一停"),
    ("渐", "循序渐进"),
    ("归妹", "有牵连，慎重"),
    ("丰", "盛极，注意回落"),
    ("旅", "在外，谨慎"),
    ("巽", "渗透，慢慢来"),
    ("兑", "悦，有喜"),
    ("涣", "散，宜化解"),
    ("节", "节制"),
    ("中孚", "诚则灵"),
    ("小过", "小事可，大事缓"),
    ("既济", "成了，但要守"),
    ("未济", "还没完，路还长"),
)


def _cast_hexagram():
    """真的掷一卦。让她有据可依，不是编的。"""
    gua = random.choice(_HEXAGRAMS)
    yao = [random.choice((6, 7, 8, 9)) for _ in range(6)]   # 老阴/少阳/少阴/老阳
    num = _HEXAGRAMS.index(gua) + 1
    return {
        "num": num,
        "name": gua[0],
        "meaning": gua[1],
        "yao": yao,
        "changing": [i + 1 for i, y in enumerate(yao) if y in (6, 9)],
    }


def _divine_prompt(info):
    """把起卦结果告诉她，让她用自己的话解。"""
    g = info.get("hexagram") or {}
    if not g:
        return ""
    yao_txt = "、".join(str(y) for y in g["yao"])
    chg = g.get("changing") or []
    chg_txt = ("动爻在第 %s 爻" % "、".join(str(x) for x in chg)) if chg else "无动爻，静卦"
    return (
        "\n\n【你刚起的一卦 · 这是真的掷出来的，照着解，别另编】\n"
        "第 %d 卦「%s」——%s\n"
        "六爻自下而上：%s\n%s\n"
        "用你自己的话解给问的人听：先说卦象，再说这卦对他眼下的事意味着什么，"
        "最后给一句实在的建议。可以说得玄一点，但不要打太极、不要「我不知道」。\n"
    ) % (g["num"], g["name"], g["meaning"], yao_txt, chg_txt)


_WEATHER_ZH = {
    "Sunny": "晴", "Clear": "晴", "Partly cloudy": "多云", "Cloudy": "阴",
    "Overcast": "阴", "Mist": "薄雾", "Fog": "雾", "Haze": "霾",
    "Smoky haze": "烟霾", "Patchy rain nearby": "周边有阵雨", "Patchy rain possible": "可能有阵雨",
    "Light rain": "小雨", "Moderate rain": "中雨", "Heavy rain": "大雨",
    "Light drizzle": "毛毛雨", "Patchy light rain": "零星小雨",
    "Thundery outbreaks possible": "可能有雷阵雨", "Light rain shower": "阵雨",
    "Moderate or heavy rain shower": "中到大阵雨",
    "Patchy snow possible": "可能有雪", "Light snow": "小雪", "Heavy snow": "大雪",
    "Light sleet": "小冰粒", "Blowing snow": "风吹雪",
}


def _wtext(en):
    t = str(en or "").strip()
    if not t:
        return ""
    return _WEATHER_ZH.get(t) or _WEATHER_ZH.get(t.replace("patchy ", "Patchy ")) or t


async def _fetch_weather(city, *, session="", visibility="private"):
    result = None
    try:
        result = await _fetch_weather_impl(city)
        return result
    finally:
        try:
            import self_model
            outcome = ('failure' if not result else 'unknown' if result.get('source') == 'search'
                       else 'success' if result.get('now_temp') is not None else 'unknown')
            self_model.record_tool_result('weather', self_model._sha(str(city)), outcome=outcome,
                                          session=session, visibility=visibility)
        except Exception as exc:
            print('[认知] 天气结果记账失败 ' + type(exc).__name__, flush=True)


async def _fetch_weather_impl(city):
    from local_weather import get
    return await get(city)


def _weather_owner(user_key, speaker_id, group_id):
    if group_id is not None:
        return False
    direct_owner = os.getenv("DIRECT_CHAT_MASTER_QQ", "").strip()
    return (user_key == "direct-master" or _is_master(speaker_id)
            or bool(direct_owner and str(speaker_id or "") == direct_owner))


async def _answer_scoped_weather(text, info, user_key, speaker_id, group_id):
    import life_line
    import local_weather
    import weather_locations

    side = info.get("side")
    city = info.get("city")
    home = _home_city_name()
    owner = _weather_owner(user_key, speaker_id, group_id)
    speaker_city = _reported_weather_city(text)
    if not speaker_city and group_id is None:
        speaker_city = weather_locations.speaker_city(weather_locations.load(), speaker_id, owner)
    if side == "speaker":
        city = speaker_city
        if not city:
            return "你在哪个城市呀？我帮你看看那边的天气。"
    if side == "contact" and (not owner or not city):
        return "想查哪个城市的天气呀？"
    if side == "bot":
        label = f"我这边（{city}）"
    elif side == "speaker":
        label = f"你那边（{city}）"
    elif side == "contact":
        label = f"{info['contact']}那边（{city}）"
    else:
        label = city
    scope = {"session": f"group:{group_id}" if group_id else str(user_key),
             "visibility": "group" if group_id else "private"}
    today = local_weather.forecast_day(text) == 0
    compare = (side == "bot" and today and speaker_city
               and speaker_city.casefold() != city.casefold())

    async def lookup(target):
        try:
            return await _fetch_weather(target, **scope)
        except Exception as exc:
            print("[天气] 查询不可用 " + type(exc).__name__, flush=True)
            return None

    async def primary():
        if city == home and today:
            try:
                cached = life_line.get_ambient_weather(max_age=2700)
            except (ValueError, OSError, TypeError) as exc:
                print("[天气] 居住地缓存不可用 " + type(exc).__name__, flush=True)
                cached = None
            if cached and cached.get("city") == city and cached.get("now_temp") is not None:
                return cached
        return await lookup(city)

    if compare:
        data, other = await asyncio.gather(primary(), lookup(speaker_city))
    else:
        data, other = await primary(), None
    answer = local_weather.render(city, data, text, place=label)
    if data and not data.get("stale") and other:
        followup = local_weather.cold_followup(speaker_city, other, qq_settings.MASTER_DISPLAY_NAME if owner else "")
        if followup:
            answer += "\n" + followup
    return answer


def _weather_prompt(city, got):
    """把真实天气给她，让她用自己的话讲。"""
    if not got:
        return (
            "\n\n【对方问天气 · 但没查到】\n"
            "问的是 %s 的天气，检索失败了。别编具体温度，"
            "就说查了下没出来，让他自己瞄一眼手机。\n" % city
        )

    if got.get("raw"):
        rows = []
        for it in got["raw"]:
            t = str(it.get("title") or "").strip()
            sn = str(it.get("snippet") or "").strip()
            if t or sn:
                rows.append("- " + (t + "：" + sn)[:170])
        return (
            "\n\n【对方问 %s 的天气 · 检索结果，照着说，别编】\n%s\n\n"
            "用你自己的口气讲清楚：温度、下不下雨、要不要带伞。不要旅游攻略腔。\n"
            % (city, "\n".join(rows))
        )

    lines = [
        "实况 %s°C（体感 %s°C），%s" % (got.get("now_temp"), got.get("feels"), got.get("desc") or "—"),
        "今天 %s~%s°C" % (got.get("today_min"), got.get("today_max")),
    ]
    if got.get("rain_chance"):
        lines.append("今天下雨概率最高 %s%%" % got["rain_chance"])
    if got.get("humidity"):
        lines.append("湿度 %s%%" % got["humidity"])
    if got.get("wind"):
        lines.append("风速 %s km/h" % got["wind"])
    if got.get("tomorrow_max"):
        lines.append("明天 %s~%s°C" % (got.get("tomorrow_min"), got.get("tomorrow_max")))
    body = "\n".join("- " + x for x in lines)

    return (
        "\n\n【对方问 %s 的天气 · 以下是刚查到的真实数据，照着说，不许编】\n%s\n\n"
        "用你自己的口气讲出来（先随口一句感受，再报数字），要说到：\n"
        "- 现在多少度、体感冷不冷/热不热；\n"
        "- 今天最高最低；\n"
        "- 会不会下雨、要不要带伞；\n"
        "- 一句实在的提醒（穿什么、别晒着之类）。\n"
        "不要写成旅游攻略，不要提城市介绍，也不许说「我不知道」。\n"
        % (city, body)
    )


def _summary_prompt(group_id):
    """让她把这段时间的聊天真总结出来。"""
    from . import memory_workers as qq_memory_workers

    try:
        cache = list(qq_history.group_message_cache.get(str(group_id), []))
    except Exception:
        cache = []
    rows = []
    for m in cache[-60:]:
        t = str(m.get("text") or "").strip()
        if not t or t.startswith("["):
            continue
        who = "我" if str(m.get("user_id")) == "BOT" else "群友"
        rows.append(who + "：" + t[:70])
    body = "\n".join(rows[-40:]) if rows else "(这段没什么可总结的)"

    mem = ""
    try:
        mem = qq_memory_workers.build_group_memory_context(group_id, query="") or ""
    except Exception:
        mem = ""

    return (
        "\n\n【对方要你总结这段时间的聊天 · 认真总结，别糊弄】\n"
        "最近的实际对话（按时间顺序）：\n" + body + "\n"
        + (("\n这个群的长期记忆（补充背景）：\n" + mem[:1200] + "\n") if mem else "")
        + "\n要求：\n"
        "- 照着上面的真实内容总结，不要编；\n"
        "- 分几条讲清楚：聊了哪几件事、谁说了什么、有没有结论；\n"
        "- 语气还是你，但**这次可以说长一点**，别再几个字打发；\n"
        "- 如果确实没什么内容，就直说「就闲扯了几句」。\n"
    )
