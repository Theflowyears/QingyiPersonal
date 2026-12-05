"""问她自己的经历、记忆与日程 —— 这类问题不进联网路由。

生产现场（2026-11-17 21:10）：

    用户：宝宝你今天都干了些什么呀
    [工具判定] action=chat（判断是对的）
    [本轮路由] waiting:search          ← 被 _needs_fresh_info 的「今天 + 什么」改判
    [私聊回复] 这个我查一下，等一下喵~
    [搜索] 她要查《宝宝你今天都干了些什么》
    [交货] 没查到能拿出来的记录

三处错叠在一起：把「今天」当时效、把整句用户话当查询实体、把答案指望在公网上。
可答案一直就在她自己的账本里（life_event / episode / 对话记忆）。

这个模块只做两件事：
  1. 判定「这句问的是不是她自己」——给路由层一个前置否决，绝不联网；
  2. 把账本里的真实记录拼成一段可以直接讲的提示块，而不是让她去查。

边界：
  · 只判「问她本人」的问题；问天气/新闻/股价这类世界事实一律放过，交回原逻辑。
  · 没有记录就说没有记录，不补、不编——提示块里明确写了这条。
  · 判定只用正则，不碰数据库；真正取数据在 answer_block()，只在命中时调用。
"""

import re
import time
import unicodedata
from datetime import datetime, timedelta

try:
    from zoneinfo import ZoneInfo
except Exception:                                    # pragma: no cover
    ZoneInfo = None

_TZ_NAME = "Asia/Hong_Kong"

# ── 判定结果 ──────────────────────────────────────────────────────────────
KIND_DAY = "day"          # 今天/昨天 都干了些什么
KIND_DATE = "date"        # 11 月 15 号那天你干嘛了
KIND_RECENT = "recent"    # 最近 / 这几天 在忙什么
KIND_RECALL = "recall"    # 记得 / 我们第一次 / 我说过什么
KIND_STATE = "state"      # 你现在在干嘛 / 心情
KIND_FUTURE = "future"    # 明天要做什么


def _tz():
    if ZoneInfo is None:
        return None
    try:
        return ZoneInfo(_TZ_NAME)
    except Exception:
        return None


def _now_dt(now=None):
    stamp = float(now if now is not None else time.time())
    tz = _tz()
    return datetime.fromtimestamp(stamp, tz=tz) if tz else datetime.fromtimestamp(stamp)


# 世界事实：这类必须留给原来的时效判定，不能被这里抢走
_FACTUAL = re.compile(
    r"天气|气温|下雨|台风|降温|下雪|空气质量|紫外线"
    r"|股价|汇率|油价|房价|金价|市值|通胀|降息|加息"
    r"|比分|赛况|战报|谁赢|夺冠|冠军|积分榜|排名|排行|销量"
    r"|新闻|热搜|头条|发布|上映|票房|定档|预告|新版本|更新公告"
    r"|多少钱|什么价|哪买|在哪买|怎么买"
    r"|几号|星期几|周几|农历|宜忌"
)

# 问她自己的记忆（比 bridge 里那条更宽：把「经历」也算进来）
_RECALL = re.compile(
    r"记得|记不记得|还记得|忘没忘|忘了没|有没有忘|印象里|印象中|回忆|想起|翻出来"
    r"|我们(的)?第一次|第一次(说话|聊天|见面|约会)|上次(我们|聊|说|见)"
    r"|以前(说过|聊过|提过|讲过)|(我|你)说过(什么|啥)|聊过什么"
    r"|最(早|初)的?记忆"
)

# 做/干/忙 这类活动动词构成的问句
_ACT = re.compile(
    r"(干|做|忙|玩|整|搞|折腾)(了|过)?(些|点)?(什么|啥|嘛|哪些|什么东西)"
    r"|在(干|做|忙|玩)(什么|啥|嘛)"
    r"|过得(怎么样|如何|咋样|好不好)"
    r"|忙(什么|啥)|忙不忙|闲不闲|干啥|做啥|干嘛"
)

# 看/写/跑 这类单字动词歧义大（「你写的什么」可能指一件东西），
# 只有带上明确时间词才算问她的经历
_ACT_EXTRA = re.compile(r"(看|写|跑|吃|睡)(了|过)?(些|点)?(什么|啥|嘛)")

# 情绪/状态询问（也不该联网，但不需要生活线内容）
_MOOD = re.compile(
    r"开心|难过|伤心|累不累|困不困|心情|情绪|生气|委屈|无聊么|无聊吗|烦不烦|状态怎么样"
)

_SCOPE_TODAY = re.compile(r"今天|今日|今儿|当天|刚才|刚刚|这一天")
_SCOPE_YESTERDAY = re.compile(r"昨天|昨儿|昨日")
_SCOPE_DAY_BEFORE = re.compile(r"大前天|前天")
_SCOPE_AGO = re.compile(r"(\d{1,2})\s*天前")
_SCOPE_RECENT = re.compile(r"最近|这几天|这两天|这段时间|这阵子|近来|前几(天|日)")
_SCOPE_FUTURE = re.compile(r"明天|明儿|后天|等下|待会|一会儿|以后|接下来")
_SCOPE_WEEKDAY = re.compile(r"(上上|上|这)?(个)?(周|星期|礼拜)([一二三四五六日天1-7])")
_SCOPE_MONTHDAY = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?")

_WEEKDAY_INDEX = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6,
                  "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5, "7": 6}

# 开头的称呼与结尾的语气词，判定前先剥掉，否则「宝宝你今天…呀」会漏
_BASE_LEAD_TERMS = ("宝宝", "宝贝", "宝", "亲爱的", "喂", "诶", "哎", "唔", "嗯")
_LEAD_CACHE = {"names": None, "regex": None}
_CQ_RE = re.compile(r"\[CQ:[^\]]*\]")
_AT_PREFIX_RE = re.compile(r"@\S+\s*")
_WHITESPACE_RE = re.compile(r"\s+")
_TAIL_PARTICLES = re.compile(r"[呀啊呢嘛啦哈哟噢喔诶欸~～\s]*$")


def _lead_address_re():
    names = []
    try:
        import project_config
        names.extend(project_config.bot_names())
    except Exception:
        pass
    terms = []
    seen = set()
    for term in (*_BASE_LEAD_TERMS, *names):
        s = str(term or "").strip()
        if s and s != "我" and s not in seen:
            seen.add(s)
            terms.append(s)
    key = tuple(terms)
    if _LEAD_CACHE["names"] != key or _LEAD_CACHE["regex"] is None:
        alts = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
        _LEAD_CACHE["names"] = key
        _LEAD_CACHE["regex"] = re.compile(rf"^(?:{alts})[\s，,、]*")
    return _LEAD_CACHE["regex"]


def normalize(text):
    """去掉 @、CQ 码、称呼、语气词，留下判定用的骨架。"""
    t = unicodedata.normalize("NFKC", str(text or ""))
    t = _CQ_RE.sub("", t)
    t = _AT_PREFIX_RE.sub("", t)
    t = _WHITESPACE_RE.sub("", t)
    lead_re = _lead_address_re()
    for _ in range(3):
        stripped = lead_re.sub("", t)
        if stripped == t:
            break
        t = stripped
    t = _TAIL_PARTICLES.sub("", t)
    return t.strip("，,。.！!？?、~～ ")


def _parse_single_day(t, now_dt):
    """解析出「她问的是哪一天」。返回 (date | None, 范围标签)。

    只有确定了具体某一天才返回日期；「最近」这种区间由调用方处理。
    """
    if _SCOPE_TODAY.search(t):
        return now_dt.date(), "今天"
    if _SCOPE_YESTERDAY.search(t):
        return (now_dt - timedelta(days=1)).date(), "昨天"
    if _SCOPE_DAY_BEFORE.search(t):
        offset = 3 if "大前天" in t else 2
        return (now_dt - timedelta(days=offset)).date(), ("大前天" if offset == 3 else "前天")
    ago = _SCOPE_AGO.search(t)
    if ago:
        days = int(ago.group(1))
        if 1 <= days <= 400:
            return (now_dt - timedelta(days=days)).date(), "%d天前" % days
    # 「上个月17号」里没有「X月」的数字，单独的 (\d+)月 匹配不到，先单独接住
    lm = re.search(r"(上个月|上月)\s*(\d{1,2})\s*[日号]?", t)
    if lm:
        day = int(lm.group(2))
        month, year = now_dt.month - 1, now_dt.year
        if month == 0:
            month, year = 12, year - 1
        if 1 <= day <= 31:
            try:
                return now_dt.replace(year=year, month=month, day=day).date(), \
                    "上个月%d号" % day
            except ValueError:
                pass
    md = _SCOPE_MONTHDAY.search(t)
    if md:
        month, day = int(md.group(1)), int(md.group(2))
        year = now_dt.year
        if "上个月" in t or "上月" in t:
            month -= 1
            if month == 0:
                month, year = 12, year - 1
        if 1 <= month <= 12 and 1 <= day <= 31:
            for candidate_year in (year, year - 1):
                try:
                    picked = now_dt.replace(year=candidate_year, month=month, day=day)
                except ValueError:
                    continue
                if picked.date() <= now_dt.date():
                    return picked.date(), "%d月%d号" % (month, day)
    wd = _SCOPE_WEEKDAY.search(t)
    if wd:
        prefix = wd.group(1) or ""
        index = _WEEKDAY_INDEX.get(wd.group(4))
        if index is not None:
            monday = now_dt - timedelta(days=now_dt.weekday())
            monday = monday.replace(hour=0, minute=0, second=0, microsecond=0)
            base = monday + timedelta(days=index)
            if prefix == "上":
                base -= timedelta(days=7)
            elif prefix == "上上":
                base -= timedelta(days=14)
            elif base.date() > now_dt.date():
                # 「周三」而本周三还没到 → 说的是上周三
                base -= timedelta(days=7)
            return base.date(), wd.group(0)
    return None, ""


def classify(text, *, now=None):
    """这句在问她自己的经历吗。不是就返回 None（交回原逻辑）。

    返回 dict：
      kind   —— day / date / recent / recall / state / future
      day    —— 具体日期（date 类的 date 对象），区间类为 None
      label  —— 人话标签（今天/昨天/11月15号/最近）
      days   —— 区间类要覆盖的天数（recent 用）
    """
    t = normalize(text)
    if len(t) < 2:
        return None
    # 世界事实让路：问天气股价新闻的，仍走原来的时效路由
    if _FACTUAL.search(t):
        return None

    recall = bool(_RECALL.search(t))
    scoped = bool(_SCOPE_TODAY.search(t) or _SCOPE_YESTERDAY.search(t)
                  or _SCOPE_DAY_BEFORE.search(t) or _SCOPE_AGO.search(t)
                  or _SCOPE_RECENT.search(t) or _SCOPE_MONTHDAY.search(t)
                  or _SCOPE_WEEKDAY.search(t))
    act = bool(_ACT.search(t)) or (scoped and bool(_ACT_EXTRA.search(t)))
    mood = bool(_MOOD.search(t))
    now_dt = _now_dt(now)

    if recall and not act:
        return {"kind": KIND_RECALL, "day": None, "label": "记得的事", "days": 0,
                "matched": _RECALL.search(t).group(0)}

    if not act:
        # 没有活动动词：只有明确在问她此刻状态时才认，避免把「你今天真好看」当问句
        if mood and re.search(r"你|现在|今天", t) and t.endswith(("吗", "么", "不")):
            return {"kind": KIND_STATE, "day": now_dt.date(), "label": "现在", "days": 0,
                    "matched": _MOOD.search(t).group(0)}
        if mood and re.search(r"你现在|今天你|你最近", t):
            return {"kind": KIND_STATE, "day": now_dt.date(), "label": "现在", "days": 0,
                    "matched": _MOOD.search(t).group(0)}
        return None

    if _SCOPE_FUTURE.search(t):
        return {"kind": KIND_FUTURE, "day": None, "label": "还没到", "days": 0,
                "matched": _SCOPE_FUTURE.search(t).group(0)}

    if _SCOPE_RECENT.search(t):
        return {"kind": KIND_RECENT, "day": None, "label": "最近这几天", "days": 7,
                "matched": _SCOPE_RECENT.search(t).group(0)}

    day, label = _parse_single_day(t, now_dt)
    if day is not None:
        kind = KIND_DAY if label in ("今天", "昨天", "前天", "大前天") else KIND_DATE
        return {"kind": kind, "day": day, "label": label, "days": 1,
                "matched": _ACT.search(t).group(0)}

    # 没有时间词但有活动动词：「你在干嘛」「都干了些什么」「忙不忙」
    if (re.search(r"你", t) or re.search(r"^在(干|做|忙)", t)
            or re.fullmatch(r"(你)?(忙不忙|闲不闲)", t)):
        return {"kind": KIND_DAY, "day": now_dt.date(), "label": "今天", "days": 1,
                "matched": _ACT.search(t).group(0)}
    return None


def is_self_query(text, *, now=None):
    """路由层用：这句是不是在问她自己的事（不该联网）。"""
    try:
        return classify(text, now=now) is not None
    except Exception:
        return False


def _fmt_lives(lives, limit=12):
    out = []
    for clock, body in lives[:limit]:
        out.append("- %s %s" % (clock, body))
    return out


def _day_section(day, label, session_id):
    import life_line
    digest = life_line.day_digest(day, session_id=session_id)
    if not digest:
        return ["（%s这一天，账本里没有留下记录）" % label], False
    return _fmt_lives(digest), True


def _recent_section(days, session_id):
    import life_line
    now_dt = _now_dt()
    lines, any_hit = [], False
    for offset in range(0, max(1, int(days))):
        day = (now_dt - timedelta(days=offset)).date()
        digest = life_line.day_digest(day, limit=8, session_id=session_id)
        if not digest:
            continue
        any_hit = True
        title = "今天" if offset == 0 else ("昨天" if offset == 1 else "%d天前" % offset)
        lines.append("%s（%s）：" % (title, day.strftime("%m-%d")))
        lines.extend("  " + item for item in _fmt_lives(digest, limit=5))
    return lines, any_hit


def _recall_section(text, session_id, speaker_id, recalled):
    """RippleMEM 检索到的东西 + 有记录的日期索引。"""
    lines = []
    try:
        if recalled is None:
            import memory_runtime
            got = memory_runtime.recall_for_turn(
                session_id or "", text, speaker_id=str(speaker_id or ""), explicit=True)
            body = str((got or {}).get("text") or "").strip()
        else:
            body = ("可用证据已列在本轮主动召回材料里。"
                    if any(item.get("source") == "memory_runtime" for item in recalled.get("selected") or [])
                    else "")
        if body:
            lines.append(body[:900])
    except Exception:
        pass
    try:
        import life_line
        days = life_line.recorded_days(back=45)
        if days:
            recent = days[-8:]
            lines.append("她有记录的日期：" + "、".join(recent))
    except Exception:
        pass
    return lines


_HEAD = "【关于你自己 · 直接讲，不要联网】"
_MENTION_RECALL = re.compile(r"^(?:你)?(?:还)?记得我(?:提过|说起过|聊过)([^，。！？?!]{2,16}?)(?:吗|么)[？?。]*$")
_DENIES_RECALL = re.compile(r"没印象|不记得|没提过|没聊过|记错")


def repair_mentioned_recall(text, answer, selected):
    """Answer a narrowly phrased recall only when the speaker's own evidence exists."""
    match = _MENTION_RECALL.fullmatch(str(text or '').strip())
    if not match:
        return answer
    topic = match[1].strip(' 「」“”"')
    if len(topic) < 2 or (topic.casefold() in answer.casefold() and not _DENIES_RECALL.search(answer)):
        return answer
    verified = any(item.get('source') == 'memory_runtime' and item.get('kind') == 'reported'
                   and item.get('same_speaker') and item.get('root_source_ids')
                   and topic.casefold() in item['text'].casefold() for item in selected)
    return f"记得呀，你提过{topic}。" if verified else answer


def answer_block(text, *, now=None, session_id="", speaker_id="", max_chars=900, recalled=None):
    """把「她自己的记录」拼成可以直接讲的提示块。没有可讲的就返回空串。

    这个块只在她被问到自己时才注入；普通聊天一个字都不会多。
    """
    q = classify(text, now=now)
    if not q:
        return ""
    kind = q["kind"]
    if kind == KIND_FUTURE:
        # 未来的事没有记录可给，但要说清「这不归检索管」
        return (_HEAD + "\n对方问的是还没发生的事。用你自己的口气说要做什么就行，"
                "不要联网、不要说「我查一下」。")
    if kind == KIND_STATE:
        return (_HEAD + "\n对方在问你自己此刻的状态。直接按你现在真实的样子答，"
                "不要联网、不要说「我查一下」。")

    body, has = [], False
    if kind == KIND_RECALL:
        body = _recall_section(text, session_id, speaker_id, recalled)
        has = bool(body)
    elif kind == KIND_RECENT:
        body, has = _recent_section(q.get("days") or 7, session_id)
    else:
        body, has = _day_section(q.get("day"), q.get("label") or "那天", session_id)

    lines = [_HEAD]
    if kind in (KIND_DAY, KIND_DATE):
        lines.append("对方问的是你自己%s的经历。下面是从你自己账本里取出来的真实记录：" % (q.get("label") or "那天"))
    elif kind == KIND_RECENT:
        lines.append("对方问的是你最近在做什么。下面是你自己记下来的：")
    else:
        lines.append("对方问的是你还记得什么。下面是检索到的、你们之间真实发生过的事：")
    lines.extend(body)
    if not has and not body:
        lines.append("（账本里确实没有对得上的记录）")
    lines.append("怎么用：")
    lines.append("· 先回答这件事本身；对方管你叫什么不重要，别拿开场纠正称呼。")
    lines.append("· 用你自己的口气讲成一两件事，别逐条念，也别说「记录显示」。")
    if kind == KIND_RECALL:
        lines.append("· 讲一条对得上的内容。谁说的就归谁，只有自己的经历才用第一人称。")
    else:
        lines.append("· 至少说出一件具体做过的事（就从上面挑），不能只说「没干什么」「发呆」。")
    lines.append("· 这些就在你脑子里，不要联网、不要说「我查一下」「等一下」。")
    if has:
        lines.append("· 只讲上面列出来的；没列到的细节不要补。")
    else:
        lines.append("· 真的没有就直说那阵子过得很平/想不起来，不要编一段经历顶上。")
    block = "\n".join(lines)
    return block[:max_chars]


def looks_like_bad_answer(text, *, now=None):
    """她给出的回答是不是「没查到/查一下」这类空转。

    只用于观测与日志，不在这里改她的输出——修的是上游不该走那条路。
    """
    if not is_self_query(text, now=now):
        return False
    return bool(re.search(r"没查到|没捞着|查一下|搜一下|没有记录|查不到", str(text or "")))
