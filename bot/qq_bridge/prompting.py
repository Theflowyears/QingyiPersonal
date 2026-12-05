"""Persona prompts, conversational signals and style context."""

import asyncio
import conversation_state
import json
import os
import random
import re
import reply_policy
import time
from pathlib import Path
from project_config import BOT_ALL_NAMES
from project_config import BOT_DISPLAY_NAME
from project_config import BOT_PERSONA
from project_config import BOT_PERSONA_NAME
from project_config import BOT_SELF_NAME
from reply_subject import _ART_REF
from . import history as qq_history
from . import settings as qq_settings


def build_addressee_hint(speaker_id, nickname="", fixed_call="", relation=""):
    """Provide the actual addressee, relationship warmth, and boundaries."""
    sid = str(speaker_id or "").strip()
    nick = str(nickname or "").strip()
    fixed = str(fixed_call or "").strip()
    rel = str(relation or "").strip()
    if sid and sid in qq_settings.MASTER_QQ_IDS:
        return (
            "\n\n现在说话的是你的「" + qq_settings.MASTER_DISPLAY_NAME + "」（主人）。"
            "你们之间最亲近熟络，说话可以带着亲近、依赖、撒娇或小情绪，需要称呼时叫「"
            + qq_settings.MASTER_DISPLAY_NAME + "」或直接顺着接话都行。个人边界和隐私照常守住。"
        )
    address = fixed or nick
    if rel:
        who = address or "这位"
        return (
            "\n\n现在说话的是「" + who + "」，你们的关系是「" + rel + "」。"
            "称呼用「" + who + "」，态度亲近又有分寸，别把别人的名字或事情混到她头上。"
        )
    if address:
        return (
            "\n\n现在说话的是熟人「" + address + "」（平常直接接话，需要称呼就叫「"
            + address + "」）。朋友相处可以开玩笑、吐槽、发小脾气或嘴硬。"
        )
    return "\n\n对方是朋友，像平时那样自然接话，可以吐槽、开玩笑或表达情绪。"


# 群聊关键词触发


BOT_PERSONA_MODE = os.getenv("BOT_PERSONA_MODE", "whale").strip().lower()


def load_bootstrap_prompt(*, conversational=False):
    # 显式外部 BOOTSTRAP.md 优先（允许用户完全自定义）
    try:
        text = Path(os.getenv("OPENCLAW_BOOTSTRAP_FILE", str(qq_settings.DATA_DIR / "BOOTSTRAP.md"))).read_text(encoding="utf-8").strip()
        if text:
            return text
    except Exception:
        pass

    # 面板可跨进程切换人设：读 data/persona_policy.json（Web 写入），env 作底
    _pmode = BOT_PERSONA_MODE
    _custom = None
    try:
        _ppath = qq_settings.DATA_DIR / "persona_policy.json"
        if _ppath.exists():
            _pol = json.loads(_ppath.read_text(encoding="utf-8"))
            _pmode = str(_pol.get("mode", _pmode)).strip().lower() or _pmode
            _custom = str(_pol.get("custom_persona", "")).strip() or None
    except Exception:
        pass

    # 清漪人设（默认）
    if _pmode == "whale":
        try:
            import whale_persona
            return whale_persona.build_persona_block() + (
                f"\n你在群里的名字是「{BOT_SELF_NAME}」，本名{BOT_PERSONA_NAME}、"
                f"外号{BOT_DISPLAY_NAME}，都是你自己。别人叫你任何一个都算叫你。"
            )
        except Exception as e:
            print(f"[人设] 加载清漪失败，回退通用助手: {e}", flush=True)

    # generic 且面板给了自定义设定 -> 用自定义
    if _custom:
        return (
            f"你是群聊里的 AI 助手。{_custom}\n"
            f"你就叫「{BOT_SELF_NAME}」，也叫{BOT_PERSONA_NAME}、{BOT_DISPLAY_NAME}——都是同一个人。\n"
            "群聊回复要简洁、自然，像正常群友聊天。"
        )

    return f"""
{BOT_PERSONA}
你就叫「{BOT_SELF_NAME}」，也叫{BOT_PERSONA_NAME}、{BOT_DISPLAY_NAME}——都是同一个人。
不要提 OpenClaw、BOOTSTRAP.md、IDENTITY.md、USER.md、工作区初始化。
不要说自己没有身份，不要让用户给你起名字。
群聊回复要简洁、自然、用现代口语。
"""


_FRESH_INFO_RE = None


# ===== 口头禅限频：白饭 / 黄焖鸡 不许每轮都用 =====
_FOOD_RE = re.compile(r"白饭|黄焖鸡|大米饭|干饭|米粒|虾|开饭|续一碗")
_FOOD_LOG = []          # 最近几轮是否用了（1/0）


def _food_would_exceed():
    """最近 4 轮里用了 2 次以上，就判定太多。"""
    recent = _FOOD_LOG[-4:]
    return sum(recent) >= 2


def _food_budget_hint():
    """给提示词的限流指令。"""
    _base = ("\n\n【吃的梗】虾/白饭/黄焖鸡/开饭是群里老梗，"
              "对方不聊吃的就别主动提，别每句都往吃上拐。\n")
    if not _FOOD_LOG:
        return _base
    used = sum(_FOOD_LOG[-4:])
    if _food_would_exceed():
        return (
            "\n\n【本轮口头禅限流 · 硬性】\n"
            "你最近几轮提白饭/黄焖鸡太多了。**这一轮一个字都不许提**：不要白饭、不要黄焖鸡、"
            "不要大米饭、不要干饭、不要米粒、不要虾、不要开饭、不要「续一碗」。换个方式说话，用别的话接。\n"
        )
    if used >= 1:
        return (
            "\n\n【口头禅限流】\n"
            "虾/白饭/黄焖鸡是你的老梗，但用得太密就成了复读机。这一轮尽量别提；"
            "真要提，最多一次，而且不要当开场白或包袱。\n"
        )
    return ""


def _food_record(answer):
    """记录本轮是否用了，供下轮判断。"""
    try:
        _FOOD_LOG.append(1 if _FOOD_RE.search(str(answer or "")) else 0)
        while len(_FOOD_LOG) > 12:
            _FOOD_LOG.pop(0)
    except Exception:
        pass


# ===== 尾巴限频：身体部位不能句句都用 =====
_TAIL_RE = re.compile(r"尾巴|尾鳍|翘尾|甩尾")
_TAIL_LOG = []          # 最近几轮是否用了

# 换着说的备选（等得久 / 情绪具象化）
_TAIL_ALTS = [
    "笨蛋等得花都谢了",
    "我快变石头了",
    "我在这儿晒成鱼干了",
    "茶都凉了",
    "我等得长草了",
    "我快被自己晾干了",
    "眼睛都看直了",
    "站这儿发半天呆了",
]


def _tail_budget_hint():
    """给提示词的尾巴限流。"""
    _base = ("\n\n【尾巴】招牌但别句句甩，四五条才一次；"
              "别总用「摇成风扇」「翘到天上」。\n")
    recent = _TAIL_LOG[-4:]
    used = sum(recent)
    if used >= 2:
        alt = _TAIL_ALTS[len(_TAIL_LOG) % len(_TAIL_ALTS)]
        return (_base +
                "\n【本轮硬性】你最近几轮已经用尾巴用太多了。**这一轮一个字都别写尾巴**，"
                "也别写尾鳍、翘尾、甩尾。要表达情绪就换个说法，比如「" + alt + "」这种，"
                "或者干脆直接说心情、说气话。\n")
    if used >= 1:
        alt = _TAIL_ALTS[len(_TAIL_LOG) % len(_TAIL_ALTS)]
        return (_base +
                "\n【本轮】尾巴刚用过，这一轮尽量别再提。真要提最多一次，"
                "而且换个说法（「" + alt + "」之类），别又是摇成风扇。\n")
    return _base


def _tail_record(answer):
    try:
        _TAIL_LOG.append(1 if _TAIL_RE.search(str(answer or "")) else 0)
        while len(_TAIL_LOG) > 12:
            _TAIL_LOG.pop(0)
    except Exception:
        pass


# 兜底的固定搭配替换：这几个已经被用烂了
_TAIL_TROPE = [
    (re.compile(r"尾巴[都又还快]?[摇翘甩][成了到得]*[个一]?风扇"), ["尾巴小晃了一下", "心里直冒泡", "乐得不行"]),
    (re.compile(r"尾巴[都又还快]?[翘摇][到了得]*天上[去]?"), ["得意得不行", "高兴得直晃", "美得冒泡"]),
]


def _scrub_tail_trope(answer):
    """把那几个用烂的固定搭配换掉，保留情绪。"""
    t = str(answer or "")
    if not t or not _TAIL_RE.search(t):
        return t
    for pat, alts in _TAIL_TROPE:
        m = pat.search(t)
        if not m:
            continue
        alt = alts[len(t) % len(alts)]
        t = t[:m.start()] + alt + t[m.end():]
    return t


# ── 1. 长度骰子 ──────────────────────────────────────
# 真人聊天，大多数消息只有几个字，偶尔才有一长段。
# 让她自己选，永远选中间值，所以这里用代码掷骰子。
_TALK_LEVEL = int(os.getenv("HUMAN_TALK_LEVEL", "3"))   # 1 冷淡 ~ 5 话痨

def _talk_level():
    """话痨程度：优先读面板配置，其次环境变量。"""
    try:
        import json as _json
        _p = os.path.join(os.getenv("DATA_DIR", "./data"), "human_policy.json")
        if os.path.isfile(_p):
            with open(_p, encoding="utf-8") as f:
                v = int((_json.load(f) or {}).get("talk_level") or 0)
                if 1 <= v <= 5:
                    return v
    except Exception:
        pass
    return max(1, min(5, _TALK_LEVEL))


# ── 2. 开头去重 ──────────────────────────────────────
_OPEN_HISTORY = []      # 最近几条的开头
# 起手语气词调色板：同一句法连续开头时轮换，防口癖复读。
_TSUN_LEADS = tuple(sorted(("啧", "欸", "唉", "哎", "哎呀", "诶嘿", "哼", "哼哼", "才不是"), key=len, reverse=True))
_TSUN_ALTS = ("欸？", "唉~", "哎", "诶嘿~", "哼", "哼哼~", "才不是…呢")


def _wp_for_note():
    """悄悄话关系设定的来源：人格包（可无）。"""
    try:
        import whale_persona as _wp
        return _wp
    except Exception:
        return None


def _open_lead(answer):
    """取开头那个语气词（去掉标点再比），没有就是空串。"""
    import re as _re_o
    t = _re_o.sub(r"[\s，。！？、…~～,.!?\"'“”‘’（）()\[\]【】]+", "",
                  str(answer or ""))
    for w in _TSUN_LEADS:
        if t.startswith(w):
            return w
    return ""


def _open_hint(answer_seed="", session_key=None):
    """她习惯每句都用「我」开头，真人不会这么自我介绍。"""
    from collections import Counter
    # 生产只看当前会话实际送达记录；无 key 的旧测试接口仍可用。
    if session_key is None:
        recent = _OPEN_HISTORY[-8:]
    elif str(session_key).startswith("group-"):
        recent = [str(m.get("text") or "") for m in
                  list(qq_history.group_message_cache.get(str(session_key)[6:], []))
                  if m.get("is_bot")][-8:]
    else:
        recent = [str(c) for r, c in list(qq_history.histories.get(session_key) or [])
                  if r == "assistant"][-8:]
    recent = [_open_lead(t) or re.sub(r"[\s，。！？、…~～,.!?]+", "", t)[:8]
              for t in recent]
    dup = ""
    if recent:
        c = Counter(recent)
        top, n = c.most_common(1)[0]
        if n >= 2 and top:
            lead = next((w for w in _TSUN_LEADS if top.startswith(w)), "")
            if lead:
                dup = ("你最近几条反复用「%s」起手，这一轮换一个表达角度，"
                       "也可以直接说事；欸、唉、哎呀等只在情绪合适时自然用，不必换词顶上。\n" % lead)
            else:
                dup = ("你最近几条都是「%s」开头，这一轮换个起手——"
                       "直接说事、或者从半句开始都行。\n" % top)
    return (
        "\n\n【起手】「我」一次回复最多一次、别放句首；"
        "想说事直接说。但别为了躲自称把话砍成一个词——短和冷是两回事。"
        "群聊和私聊都可爱傲娇、嘴硬心软，不靠刻薄显个性。"
        "啧/欸？/唉~/哎/哎呀/诶嘿~/哼/哼哼~按当前情绪自然选，可以不用，不轮换、不套概率模板。\n"
        + dup
    )


def _open_record(answer):
    """记下发出去的开头。

    以前只留 2 个字（「笨蛋」「啧」这种），于是「笨蛋主人，大半夜不睡觉发这个？」
    和两分钟后的「笨蛋主人，大半夜不睡觉就为了逗我？」在她眼里是两回事——
    挡掉的是语气词，没挡掉整句模板。现在记 8 个字，正好卡住「称呼+起手式」。
    """
    try:
        import re as _re_r
        t = _re_r.sub(r"[\s，。！？、…~～,.!?\"'“”‘’（）()\[\]【】]+", "",
                      str(answer or ""))
        if not t:
            return
        _OPEN_HISTORY.append(t[:8])
        while len(_OPEN_HISTORY) > 12:
            _OPEN_HISTORY.pop(0)
    except Exception:
        pass


_SLEEP_STEP = 5.0


async def _config_aware_sleep(read, step=_SLEEP_STEP):
    """分段睡到 read() 给的秒数；期间面板把参数改了，就立刻结束这一觉。

    原来两处直接 sleep(那个间隔常量)：
    巡群间隔默认 3 小时，主人把 3 小时改成 30 秒以后，正在睡的这一次照旧睡满
    3 小时 —— 面板上写着「立刻生效」，实际看起来就是「改了没生效」。
    分段以后最长 5 秒醒来重读，下一轮自然用新值。
    """
    def _num(value):
        try:
            return max(0.0, float(value or 0))
        except (TypeError, ValueError):
            return 0.0

    target = _num(read())
    slept = 0.0
    while slept < target:
        nap = min(max(0.1, float(step)), target - slept)
        await asyncio.sleep(nap)
        slept += nap
        if _num(read()) != target:
            return


# ── 3. 情绪基线 ──────────────────────────────────────
def _reply_tone_hint(scope=None):
    try:
        import expression_gate
        block, source = expression_gate.reply_tone(scope=scope)
        if block:
            return block, source
    except Exception as exc:
        print("[情感接管] 回复语气读取失败 " + type(exc).__name__, flush=True)
    return "", "surface"


# ── 4. 记忆疲劳：重复的话会腻，隔久了又会想提 ──────────
# 同一样东西连着提会腻；隔得久了，新鲜感又回来。
# 衰减看「最近提了几次」，恢复看「多久没提」。
_MEMORY_FILE = os.path.join(qq_history.MEMORY_DIR, "topic_fatigue.json")
_FATIGUE = {}       # topic -> {"n": 次数, "last": 时间戳}


def _load_fatigue():
    global _FATIGUE
    try:
        if os.path.isfile(_MEMORY_FILE):
            with open(_MEMORY_FILE, encoding="utf-8") as f:
                got = json.load(f) or {}
            if isinstance(got, dict):
                _FATIGUE = got
    except Exception:
        pass


def _save_fatigue():
    try:
        os.makedirs(os.path.dirname(_MEMORY_FILE), exist_ok=True)
        tmp = _MEMORY_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_FATIGUE, f, ensure_ascii=False)
        os.replace(tmp, _MEMORY_FILE)
    except Exception:
        pass


# 多久没提算「新鲜感恢复」（秒）
FATIGUE_RECOVER = float(os.getenv("FATIGUE_RECOVER_SECONDS", str(6 * 3600)))


def _fatigue_score(topic):
    """返回 0~1：越接近 1 越腻，越接近 0 越新鲜。

    衰减：提得多就腻（每提一次 +0.35，上限 1）
    恢复：隔得久就回血（超过 6 小时开始线性回落，24 小时归零）
    """
    item = _FATIGUE.get(str(topic))
    if not item:
        return 0.0
    n = float(item.get("n") or 0)
    last = float(item.get("last") or 0)
    if n <= 0:
        return 0.0
    age = max(0.0, time.time() - last)
    # 基础腻度
    base = min(1.0, n * 0.35)
    # 时间恢复：6 小时内不恢复，6~30 小时之间线性回落到 0
    if age <= FATIGUE_RECOVER:
        recover = 0.0
    elif age >= 30 * 3600:
        recover = 1.0
    else:
        recover = (age - FATIGUE_RECOVER) / (30 * 3600 - FATIGUE_RECOVER)
    return max(0.0, base * (1.0 - recover))


def _fatigue_touch(topic):
    """这个话题又提了一次。"""
    k = str(topic)
    it = _FATIGUE.setdefault(k, {"n": 0, "last": 0})
    # 隔很久才提的，先把计数打个折（相当于重新开始积累）
    age = time.time() - float(it.get("last") or 0)
    if age >= 30 * 3600:
        it["n"] = 0
    it["n"] = float(it.get("n") or 0) + 1
    it["last"] = time.time()
    # 只保留最近 200 个话题
    if len(_FATIGUE) > 200:
        old = sorted(_FATIGUE.items(), key=lambda x: x[1].get("last", 0))[:50]
        for k2, _ in old:
            _FATIGUE.pop(k2, None)
    _save_fatigue()


# ── 6. 真人语感：让她看看群里的人是怎么说话的 ──────────
def _human_samples(group_id, n=6):
    """从群里捞几条真人的短消息当语感样本。"""
    try:
        cache = list(qq_history.group_message_cache.get(str(group_id), []))[-120:]
        pool = []
        for m in cache:
            if str(m.get("user_id")) == "BOT":
                continue
            t = str(m.get("text") or "").strip()
            if not t or t.startswith("[") or len(t) > 30:
                continue
            if len(t) < 1:
                continue
            pool.append(t)
        if not pool:
            return []
        if len(pool) <= n:
            return pool
        return random.sample(pool, n)
    except Exception:
        return []


# ── 真人聊天语料库：把群友真实发言收集起来当语感素材 ──
CHAT_CORPUS = os.path.join(os.getenv("DATA_DIR", "./data"), "chat_corpus")
CHAT_CORPUS_FILE = os.path.join(CHAT_CORPUS, "真人聊天.txt")
_CHAT_SEEN = set()


def _chat_corpus_ok(text):
    """这条真人消息值不值得进语料库。"""
    t = str(text or "").strip()
    if len(t) < 2 or len(t) > 40:
        return False
    if t.startswith("[") or t.startswith("{"):
        return False
    if t in ("图片", "表情", "语音", "视频", "文件"):
        return False
    # 纯符号/纯数字没语感价值
    if not re.search(r"[\u4e00-\u9fa5]", t):
        return False
    # 连续重复字符（刷屏）
    if re.search(r"(.)\1{4,}", t):
        return False
    return True


def _load_chat_seen():
    """读已有语料，避免重复写入。"""
    try:
        if os.path.isfile(CHAT_CORPUS_FILE):
            with open(CHAT_CORPUS_FILE, encoding="utf-8") as f:
                for line in f:
                    t = line.strip().lstrip("-").strip()
                    if t:
                        _CHAT_SEEN.add(t)
        print("[语料] 真人聊天样本 %d 条" % len(_CHAT_SEEN), flush=True)
    except Exception:
        pass


def harvest_chat_corpus(group_id, limit=40):
    """从最近的群聊里收一批真人发言进语料库。"""
    try:
        cache = list(qq_history.group_message_cache.get(str(group_id), []))[-limit:]
    except Exception:
        return 0
    add = []
    for m in cache:
        if str(m.get("user_id")) == "BOT":
            continue
        t = str(m.get("text") or "").strip()
        if not _chat_corpus_ok(t) or t in _CHAT_SEEN:
            continue
        _CHAT_SEEN.add(t)
        add.append(t)
    if not add:
        return 0
    try:
        os.makedirs(CHAT_CORPUS, exist_ok=True)
        with open(CHAT_CORPUS_FILE, "a", encoding="utf-8") as f:
            for t in add:
                f.write(t + "\n")
        print("[语料] 收了 %d 条真人聊天（共 %d 条）" % (len(add), len(_CHAT_SEEN)), flush=True)
    except Exception as e:
        print("[语料] 写入失败 " + type(e).__name__, flush=True)
        return 0
    return len(add)


async def chat_corpus_worker():
    """定时把群里真人发言收进语料库。"""
    await asyncio.sleep(120)
    while True:
        try:
            for gid in list(qq_history.group_message_cache.keys()):
                harvest_chat_corpus(gid)
        except Exception as e:
            print("[语料] 采集异常 " + type(e).__name__, flush=True)
        await asyncio.sleep(1800)     # 每 30 分钟


def _human_style_hint(group_id):
    """真人语感：这批样本是她这个群的实际说话方式。"""
    smp = _human_samples(group_id, 6)
    if len(smp) < 3:
        return ""
    lines = "\n".join("- " + x for x in smp)
    return (
        "\n\n【群里真人是怎么说话的 · 就照这个样子】\n"
        + lines +
        "\n看出来了吧：真人的话很短、很碎，经常就两三个字，"
        "不解释、不收尾、也不总结。你不用每条都说得比他们完整。\n"
    )


def _recent_topics(group_id, limit=5):
    """从最近的群聊里捞几个话题词，用来算疲劳度。"""
    try:
        cache = list(qq_history.group_message_cache.get(str(group_id), []))[-30:]
        if not cache:
            return []
        words = {}
        KEYS = ("虾", "白饭", "黄焖鸡", "尾巴", "抽卡", "明日方舟", "提弗洛斯",
                "画画", "唱歌", "加班", "睡觉", "游戏", "小说")
        for m in cache:
            t = str(m.get("text") or "")
            for w in KEYS:
                if w in t:
                    words[w] = words.get(w, 0) + 1
        return [w for w, _ in sorted(words.items(), key=lambda x: -x[1])][:limit]
    except Exception:
        return []


def _fatigue_hint(topics):
    """给提示词：哪些梗她该腻了，哪些又该想起来了。"""
    if not topics:
        return ""
    tired, fresh = [], []
    for t in topics[:6]:
        sc = _fatigue_score(t)
        if sc >= 0.7:
            tired.append((t, sc))
        elif sc <= 0.1 and _FATIGUE.get(str(t)):
            fresh.append(t)
    if not tired and not fresh:
        return ""
    parts = ["\n\n【你对这些事的兴趣 · 会变的】"]
    for t, sc in tired:
        parts.append("- 「%s」你最近提得太多了，已经有点腻，这一轮别再当主角。" % t)
    for t in fresh:
        parts.append("- 「%s」好些时候没提了，忽然想起来还挺有兴致。" % t)
    parts.append("兴趣是会变的：说腻了就会淡，隔久了又会重新想聊。")
    return "\n".join(parts) + "\n"


# ===== 时间感知：让她知道现在几点、隔了多久 =====
TZ_OFFSET_HOURS = float(os.getenv("BOT_TZ_OFFSET", "8"))   # 重庆 UTC+8
LAST_TALK_FILE = os.path.join(qq_history.MEMORY_DIR, "last_talk.json")
_last_talk = {}          # user_key -> epoch


def _load_last_talk():
    global _last_talk
    try:
        if os.path.isfile(LAST_TALK_FILE):
            with open(LAST_TALK_FILE, encoding="utf-8") as f:
                got = json.load(f) or {}
            if isinstance(got, dict):
                _last_talk = {str(k): float(v) for k, v in got.items() if v}
        print("[时钟] 已加载 %d 个会话的上次说话时间" % len(_last_talk), flush=True)
    except Exception as e:
        print("[时钟] 加载失败 " + type(e).__name__, flush=True)


def _save_last_talk():
    try:
        os.makedirs(os.path.dirname(LAST_TALK_FILE), exist_ok=True)
        tmp = LAST_TALK_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_last_talk, f, ensure_ascii=False)
        os.replace(tmp, LAST_TALK_FILE)
    except Exception:
        pass


def _now_local():
    """按固定时区算当地时间，不受服务器时区影响。"""
    from datetime import datetime, timezone, timedelta
    return datetime.now(timezone(timedelta(hours=TZ_OFFSET_HOURS)))


def _part_of_day(hour):
    if hour < 5:
        return "凌晨"
    if hour < 8:
        return "清晨"
    if hour < 11:
        return "上午"
    if hour < 13:
        return "中午"
    if hour < 17:
        return "下午"
    if hour < 19:
        return "傍晚"
    if hour < 23:
        return "晚上"
    return "深夜"


def _gap_text(sec):
    """把间隔说成人话。"""
    if not sec or sec <= 0:
        return ""
    if sec < 90:
        return "你们刚聊过没一会儿"
    m = int(sec / 60)
    if m < 60:
        return "上次说话是 %d 分钟前" % m
    h = int(m / 60)
    if h < 24:
        return "上次说话是 %d 小时前" % h
    d = int(h / 24)
    if d < 30:
        return "上次说话是 %d 天前" % d
    return "上次说话是 %d 个月前" % int(d / 30)


def _time_block(user_key, idle_seconds=None):
    """给她一段「现在」——不一定要说出来，但要让她心里有数。"""
    now = _now_local()
    wd = "一二三四五六日"[now.weekday()]
    sec = idle_seconds
    if sec is None and user_key:
        prev = _last_talk.get(str(user_key))
        if prev:
            sec = time.time() - float(prev)

    lines = [
        "\n\n【现在是什么时候 · 你心里有数就行】",
        "现在是 " + now.strftime("%Y年%m月%d日") + " 星期" + wd
        + " " + now.strftime("%H:%M") + "（中国时间 UTC+8，"
        + _part_of_day(now.hour) + "）。",
    ]
    gap = _gap_text(sec)
    if gap:
        lines.append(gap + "。")
    lines.append("时间只用来理解对话。对方说的事和时间有关时再提。")
    return "\n".join(lines)


def _record_whisper_exchange(user_key, user_text, bot_text, group_id=None, speaker_id=""):
    """主人在 QQ 私聊里说的话，归到「悄悄话」里。

    ⚠️ 必须排除本来就是从悄悄话/愿望墙发起的那几路调用，
    否则愿望回复会被重复写进悄悄话，两个面板就串台了。
    """
    if group_id:
        return                      # 只有私聊才算
    if str(user_key or "").startswith(("whisper", "wish")):
        return                      # 控制台悄悄话/愿望墙发起的，别再记一遍
    try:
        if str(speaker_id) not in {str(x) for x in qq_settings.MASTER_QQ_IDS}:
            return                  # 只收主人的私聊
    except Exception:
        return
    try:
        import whisper
        u = str(user_text or "").strip()
        b = str(bot_text or "").strip()
        if u or b:
            whisper.add_exchange(u[:600], b[:600])
    except Exception as _we:
        print("[悄悄话] 记录失败 " + type(_we).__name__, flush=True)


def _mark_talk(user_key):
    if not user_key:
        return
    _last_talk[str(user_key)] = time.time()
    _save_last_talk()


def _scrub_scene_answer(text, scene="group"):
    """「别摆烂」那套拦截只在群聊生效。

    私聊里她应该能直说「这张我看不清，你把字拍大点」——
    以前 _scrub_img_lazy 无差别地把这类话全换掉，等于禁止她承认看不清，
    她只剩两条路：摆烂式胡诌，或者硬编一个看到的细节。
    硬编比说看不清更不像人，也更糟：错的东西会进她的记忆。
    """
    t = str(text or "")
    return t


def _is_question(text):
    """判断是不是在问问题（区别于闲聊和陈述）。"""
    t = str(text or "").strip()
    if re.search(r"[?？]", t) or t in {"谁", "谁啊", "在哪", "为什么", "怎么了", "咋办"}:
        return True
    if len(t) < 4:
        return False
    pat = r"什么|怎么|怎样|如何|谁|哪里|哪个|哪|为什么|为何|多少|几|多久|多长|多大|多远|哪年" \
          r"|是不是|能不能|有没有|可不可以|算不算|对不对|行不行|是真的吗|还是|是否|有无|吗$|呢$|嘛$"
    return bool(re.search(pat, t))


_TRIVIAL_SOCIAL = None


def _is_trivial_social(text):
    """纯寒暄/情绪，不值得联网。"""
    global _TRIVIAL_SOCIAL
    if _TRIVIAL_SOCIAL is None:
        _TRIVIAL_SOCIAL = re.compile(
            r"^(在吗|在不在|在么|你好|您好|早安|早上好|晚上好|中午好|下午好|晚安"
            r"|吃了吗|吃了没|睡了吗|困吗|累吗|忙吗|(在)?干啥|(在)?干嘛(呢|嘛|啊)?"
            r"|哈哈+|笑死|草|666+|牛+|好+|嗯+|哦+|啊+|6+)"
            r"[啊呀呢吧哦喔~～!！。.？?]*$"
        )
    t = re.sub(r"\s+", "", str(text or ""))
    return bool(_TRIVIAL_SOCIAL.match(t))


# 这些是问「你」，不是在问世界，不该联网
_SOCIAL_Q = re.compile(
    r"等(你|您)?[^，。！？,.!?]{0,3}久|怎么才?回来|你(在|去)哪"
    r"|为什么(不|没)理(我|人)|在忙(什么|啥|吗)|你(累|困|饿|困不|累不)"
    r"|想(我|你)了?吗|干嘛去了|跑哪去了"
)


# 明确在问作品/角色时才放行搜索
_ASK_MEDIA = re.compile(
    r"小说|作品|角色|动漫|漫画|番剧|游戏里|原著|设定|同人|扮演的|饰演|原著里的"
    r"|干员|原型|配音|声优|cos|真人|演员|同名|撞名|哪个游戏|哪部"
)


# 纯寒暄式的「今天/最近 + 怎么样」不是在问世界，不需要查日历
_PURE_SOCIAL_Q = re.compile(
    r"^(今天|昨晚|最近|这几天|这两天|现在)?\s*(过得?|过得)?\s*(怎么样|如何|咋样|还好吗|好吗|"
    r"在干嘛|在干嘛呢|忙不忙|吃了?没|睡了吗|睡没睡)[?？。！!]*$"
)


_DIRECT_ANSWER_FALLBACK = reply_policy.DIRECT_UNANSWERED


def _simple_greeting(text):
    value = re.sub(r"[。！!~～]+$", "", str(text or "").strip()).strip().lower()
    return {
        "你好": "你好呀。", "你好呀": "你好呀。", "大家好": "大家好呀。",
        "哈喽": "哈喽。", "嗨": "嗨。", "hi": "Hi!", "hello": "Hello!",
        "早安": "早安。", "早上好": "早上好。", "午安": "午安。",
        "晚安": "晚安，好梦。", "晚上好": "晚上好。",
    }.get(value, "")


def _shared_video_context(text, session):
    """回到本人收到过的分享，用视频笔记消解人名。"""
    if not session.startswith("private:"):
        return ""
    question = re.compile(r"([一-鿿]{2,16}?)\s*(?:是)?谁(?:啊|呀|呢)?[？?。]*")
    match = next((m for line in reversed(str(text).splitlines())
                  if (m := question.fullmatch(line.strip()))), None)
    if not match:
        return ""
    entity = match.group(1)
    try:
        import self_model
        import bili
        for action in self_model.recent_accepted_dm(session, time.time() - 2 * 86400):
            if entity not in action["text"]:
                continue
            for ref in action["event_ids"]:
                source = self_model.get_event(ref)
                if not source or source["kind"] != "tool_result":
                    continue
                if (source["visibility"] != "public"
                        and conversation_state.normalize_session(source["session"]) != session):
                    continue
                if not self_model.evidence_valid("event", ref):
                    continue
                payload = json.loads(source["payload"])
                if payload.get("tool") != "bili" or payload.get("ok") is not True:
                    continue
                note = bili.note_for(payload.get("ref"), event_id=ref)
                if not note or note.get("event_id") != ref:
                    continue
                title = str(note.get("title") or "").strip()
                material = str(note.get("vision_overview") or note.get("reaction") or "").strip()
                if title and entity in (material + action["text"]):
                    return ("此前分享的视频《" + title[:120] + "》里提到了" + entity
                            + "。视频笔记：" + material[:360])
    except Exception as exc:
        print("[分享溯源] 读取失败 " + type(exc).__name__, flush=True)
    return ""


def _is_pure_social(text):
    """整句就是在寒暄，没有可查的实事。"""
    return bool(_PURE_SOCIAL_Q.match(str(text or "").strip()))


# 问感情/问熟人/寒暄撒娇：答案在她自己或对方身上，联网查回来必然是噪音。
_SOCIAL_EMOTION = re.compile(
    r"开心|高兴|快乐|想我|想你|想不想|喜欢我|喜欢你|爱我|爱不爱|喜不喜欢|是不是喜欢|是不是想"
    r"|抱抱|亲亲|贴贴|么么|晚安|早安|午安|笨蛋|傻瓜|坏蛋|呜呜|嘿嘿|嘻嘻|困不困|累不累|饿不饿"
    r"|梦里|起床|睡觉觉|好想你|想你了|摸摸头|挠挠|陪我|理我|有没有想|有没有乖乖|好不好呀|好不好嘛")
# 带这些实事名词的不是寒暄，是真要查的事。
_SOCIAL_FACTUAL_NOUN = re.compile(
    r"天气|气温|新闻|热搜|综艺|节目|电影|电视剧|夺冠|冠军|比赛|股价|概率|Mon3tr|明日方舟"
    r"|干员|攻略|出装|设定|原型|诺贝尔|票房|赛程|汇率|油价")


def _is_social_question(text):
    """这句是在问感情/问熟人/寒暄撒娇，不是在向全世界查资料。

    必须挡在 _needs_fresh_info 前面：「今天开心吗」会被它的「今天 + 吗」弱时效
    规则抢先判成时效问题，于是睡前闲聊被拖去跑 Bing，查不到再甩一篇失败交代。
    点名要查/要办（帮我查、帮我写）和带实事名词的仍是正事，不算社交。
    """
    from . import lookup as qq_lookup

    t = re.sub(r"\s+", "", str(text or ""))
    if not t:
        return False
    if qq_lookup._explicit_lookup(t) or qq_lookup._OWED_TASK.search(t):
        return False
    if _SOCIAL_FACTUAL_NOUN.search(t):
        return False
    return bool(_SOCIAL_EMOTION.search(t))


def _is_own_name_ask(text):
    """这句话是不是只在问「她自己是谁」。

    示例角色的名字在网上一搜可能撞上别的作品角色，
    搜回来只会污染她对自己的认知（之前就答过"这名字是某小说里石昊的老婆"）。
    """
    t = str(text or "")
    names = [n for n in BOT_ALL_NAMES if n and len(n) >= 2]
    if not names:
        return False
    hit = any(n in t for n in names)
    if not hit:
        return False
    # 明确在问"哪个作品里的xxx"才需要查
    if _ASK_MEDIA.search(t):
        return False
    return True


# 问的是「她自己记得什么 / 她是谁 / 她偏好什么」：答案在她自己的记忆里，
# 联网只会搜到同名的别人。生产现场：「宝宝你现在对我最早的记忆是什么」
# 被「现在 + 什么」判成时效问题，一句心里话被送去 waiting:search。
_SELF_MEMORY = re.compile(
    r"记忆|记得|记不记得|还记得|忘没忘|印象里|最早|最初|第一次|以前|小时候"
    r"|生日|几岁|多大年纪|你(叫|是)什么|你是谁|你的名字"
    r"|你(最)?(喜欢|讨厌|怕)什么|我们(的)?(记忆|第一次|过去|从前|以前|故事|约定)")


def _is_self_memory_ask(text):
    """这句是不是在问她自己的记忆/身份/偏好——这类不该联网。

    带实事名词（天气/新闻/Mon3tr）或点名要查的仍是正事，不算。
    """
    from . import lookup as qq_lookup

    t = re.sub(r"\s+", "", str(text or ""))
    if not t:
        return False
    if _SOCIAL_FACTUAL_NOUN.search(t) or qq_lookup._explicit_lookup(t):
        return False
    return bool(_SELF_MEMORY.search(t))


_PRONOUN_START = ("它", "他", "她", "这", "那", "这个", "那个", "这些", "那些",
                   "这里", "那里", "他俩", "他们", "俩", "对方", "前者", "后者")
_ANAPHORA = re.compile("^(" + "|".join(_PRONOUN_START) + ")")


def _last_entity(history):
    """从上一轮里挑一个最像「被指代的对象」的东西：名词性、够长、出现晚。"""
    try:
        import text_tokens as _tt
        for role, content in reversed(list(history or [])[-4:]):
            words = _tt.content_words(content)
            # 取这条消息里最后一个 ≥3 字的实词（中文里多数是专名或复合名词）
            for w in reversed(words):
                if len(w) >= 3:
                    return w
        return ""
    except Exception:
        return ""


def build_recall_query(history, text, max_chars=160):
    """把「这一句 + 最近上下文」拼成检索用的查询，并顺手解掉指代。

    以前三处检索传的都是原始单条消息（:4786 / :5069 / :5226），
    实测消息平均 8.8 字、只有 2.21 个实词，8.8% 一个实词都没有 ——
    「它有什么用」这种句子拿去做词法检索必然是空，然后落进各库兜底，
    兜底给的又是「按重要度排的老条目」，于是她答得驴唇不对马嘴。
    """
    t = str(text or "").strip()
    if not t:
        return ""
    from tool_intent import local_state_query
    if local_state_query(t):
        return t[:max_chars]
    rows = list(history or [])
    if rows and rows[-1][0] == "user" and str(rows[-1][1] or "").strip() == t:
        rows = rows[:-1]
    rows = rows[-3:]
    tail = " ".join(str(c or "").strip() for _r, c in rows if str(c or "").strip())
    q = t
    if _ANAPHORA.match(t):
        ent = _last_entity(rows)
        if ent:
            q = ent + " " + t
    if tail:
        # 上下文只作补充，且放在后面：这一句本身权重最高
        q = (q + " " + tail)[:max_chars]
    return " ".join(q.split())


def _dyn_facts_budget(q):
    """按这句话的具体程度给群记忆预算：问得越具体带得越多，纯寒暄少带。"""
    base = int(os.getenv("GROUP_MEMORY_CONTEXT_MAX_CHARS", "550"))
    try:
        import web_search as _ws
        toks = _ws._anchor_tokens(q)
    except Exception:
        return base
    if not str(q or "").strip() or not toks:
        return max(260, base - 200)
    if len(toks) >= 3:
        return base + 450
    return base


def _should_web_search(text):
    """回答前要不要先联网查一下。

    1. 时效性问题（天气/股价/新闻/谁赢…）—— 必查；
    2. 群友在提问且不是纯寒暄 —— 查一下更稳，宁可慢点也别敷衍。
    """
    from . import lookup as qq_lookup
    from . import tool_requests as qq_tool_requests

    from tool_intent import request_text, network_forbidden, local_state_query
    if network_forbidden(text) or local_state_query(text):
        return False
    # 问她自己的经历/记忆/日程：答案在她自己的账本里，联网只会搜到同名的别人。
    # 必须挡在 _needs_fresh_info 前面——「今天 + 什么」那条弱时效规则会把
    # 「宝宝你今天都干了些什么呀」判成时效问题（生产 11-17 21:10 现场）。
    try:
        import self_query as _sq
        if _sq.is_self_query(text):
            return False
    except Exception:
        pass
    t = request_text(text)
    if not t:
        return False
    if qq_lookup._explicit_lookup(t):
        return True
    if qq_tool_requests._I_WEATHER.search(t) and qq_tool_requests._classify_intent(t)[0] == 'chat':
        return False
    # 吐槽优先于「提问就查」：抱怨「为什么你们都单抽六星」不是求资料。
    # 但明确说「帮我查一下」的仍然查，别把办事也一起挡掉。
    if qq_lookup._is_venting(t) and not re.search(r"帮我|帮忙|替我|给我|麻烦|查一下|查查|搜一下|你去查", t):
        return False
    if _is_trivial_social(t):
        return False
    # 纯寒暄（「今天怎么样」「最近怎么样」）不联网。
    # 必须放在 _needs_fresh_info 之前：「今天」这类词会命中它的时效性规则提前
    # return True，搜回来的「日历网/黄历值神」纯属噪音。
    try:
        if _is_pure_social(t):
            return False
    except Exception:
        pass
    # 问感情/寒暄撒娇不联网，且必须挡在 _needs_fresh_info 前面：
    # 「今天开心吗」会被它的「今天 + 吗」弱时效规则抢先判成时效问题。
    try:
        if _is_social_question(t):
            return False
    except Exception:
        pass
    # 问她自己的记忆/身份/偏好不联网，同样挡在 _needs_fresh_info 前面：
    # 「现在 + 什么」会把它当成时效问题，但那句问的是她自己的记忆。
    try:
        if _is_self_memory_ask(t):
            return False
    except Exception:
        pass
    if _needs_fresh_info(t):
        return True
    # 问「你」不是在问世界：等你多久、怎么才回来、跑哪去了 这类不联网
    try:
        if _SOCIAL_Q.search(t):
            return False
    except Exception:
        pass
    # 提到她自己的名字不用联网。
    # 搜「清漪」会命中某小说里的同名角色，她就顺口来一句
    # 「这名字好像也是某小说里石昊的老婆？」——那不是她，查它没意义。
    # 例外：明确在问作品/角色（「小说里的清漪是谁」）才查。
    try:
        if _is_own_name_ask(t):
            return False
    except Exception:
        pass
    # 聊画的时候不用联网：画是她自己画的，答案在自己手上
    try:
        if _ART_REF.search(t) and not re.search(r"谁|哪个|什么|查|搜|资料|设定", t):
            return False
    except Exception:
        pass
    if re.search(r"(?:《[^》]{2,40}》|(?:刷到|看到|在看|看了)[了过]?[^。！？]{2,24}(?:的片段|的预告|的剪辑)|[\w\u4e00-\u9fff]{2,24}[，,：:]?\s*是(?:一[个部档款])?[^。！？]{0,5}(?:综艺|节目|电影|电视剧|游戏))", t):
        return True
    if not _is_question(t):
        return False
    # 兜底以前是「是疑问句就查」，于是「你cos谁」「能不能成团」也被拖去跑一趟 Bing，
    # 查回来的是「这」的笔画页 —— 提问不等于要向全世界查。
    # 答案在对话里、在她自己的身上的那些，交给她自己的 [[查: …]] 标记去决定。
    try:
        import web_search
        return web_search.looks_searchable(t)
    except Exception:
        return True

def _needs_fresh_info(text):
    """判断问题是不是"需要最新消息"。

    分两档，避免闲聊里的"今天好困啊"也去搜一轮：
      强信号：天气/股价/新闻/比分/谁赢…… 命中即搜
      弱信号：今天/今年/最近…… 必须同时带疑问或信息名词才搜
    """
    global _FRESH_INFO_RE
    if _FRESH_INFO_RE is None:
        _FRESH_STRONG = re.compile(
            r"天气|气温|下雨|股价|汇率|油价|房价|金价|比分|赛况|战报"
            r"|新闻|热搜|头条|最新消息|发布了吗|上映|票房|定档"
            r"|谁赢|冠军|夺冠|得主|获奖|诺奖|诺贝尔"
            r"|多少钱|什么价|市值|销量|排行|排名"
        )
        _FRESH_WEAK_TIME = re.compile(r"今天|明天|昨天|今年|去年|现在|目前|最近|最新|刚刚")
        _FRESH_ASK = re.compile(r"谁|什么|多少|怎么|怎样|如何|哪|几点|几号|吗|呢|查|是不是")
        _FRESH_INFO_RE = (_FRESH_STRONG, _FRESH_WEAK_TIME, _FRESH_ASK)
    strong, weak_time, ask = _FRESH_INFO_RE
    t = str(text or "")
    if not t:
        return False
    if strong.search(t):
        return True
    return bool(weak_time.search(t) and ask.search(t))

def get_system_prompt(*, conversational=False):
    _base = load_bootstrap_prompt(conversational=conversational) + """

【群聊要点】（表情规范见上文，不重复）
- 你在 QQ 群/私聊里，自己知道身份，别报文件名、别自称模型。
- 技术问题可以认真答，但不要写成论文。
- 要 @ 某人就用 @QQ号 或 @昵称。
- 不要写 [可爱] 这类方括号表情码，也不要用 emoji 符号脸；要俏皮就好好说话。
- 真不知道的事实（新闻/天气/作品/人名），用 [[查: 关键词]] 标记，系统查完给你再答。
  闲聊寒暄不要用，同一轮只查一次。
"""
    # 【缓存优化】人格成长档案和自定义记忆每轮都可能变。
    # 留在 system 里就等于把上下文缓存切断，所以拆出去，由 ask_openclaw 塞进 user 末尾。
    #
    # 例外：主人手写的「必须记住的事」内容是固定的（存在 custom_memory.json），
    # 它放 user 末尾每轮要现算 381 字；挪进 system[0] 就能跟着人格块一起缓存。
    try:
        import custom_memory as _cm0
        _master = _cm0.build_block()
        if _master:
            _base = _base + _master
    except Exception:
        pass
    # 【身份层常驻】以前这层只在消息命中「你是谁/还记得」这类信号时才出现，
    # 实测 94.9% 的真实消息落在浅层 —— 档案写了却进不了提示词。
    # 它是「她一直是什么样」，不该看场合才想起来；而且按天快照，
    # 字节稳定，放进这里正好跟着前缀一起缓存，不额外花钱。
    try:
        import memory_depth as _md0
        _ident = _md0.identity_block()
        if _ident:
            _base += "\n\n" + _ident
    except Exception as _ie:
        print("[身份层] 注入失败 " + type(_ie).__name__, flush=True)
    return _base


def get_persona_context(query="", session_key="", manifest=None):
    """会变的部分（分层记忆、主人手写记忆），放到 user 尾部，不破坏 system 缓存。

    记忆分三层：浅层是刚聊的，中层是这阵子的，深层是她一直的样子。
    按这句话的深度决定翻几层——闲聊别把一辈子的东西糊到脸上。
    """
    _out = ""
    try:
        import memory_depth
        _pb = memory_depth.build(query=query, session_key=session_key,
                                 manifest=manifest)
        if _pb:
            _out += _pb
    except Exception as _e:
        print("[记忆] 分层注入失败 " + str(_e)[:60], flush=True)
        try:
            import persona_growth
            if not session_key:
                _out += persona_growth.build_block(query=query)
        except Exception:
            pass
    # 【注意】custom_memory 已经并入 system[0]（可缓存），这里不再重复塞，
    # 否则同一段内容在一轮请求里出现两次，白花 token。
    return _out

def get_task_system_prompt():
    return get_system_prompt() + """

你现在处于“任务执行模式”。

任务执行规则：
1. 你要把用户给出的复杂任务拆成若干步执行。
2. 每一轮只输出当前步骤的执行结果，不要一次性写完所有轮次。
3. 如果任务尚未完成，请在回复最后写：[CONTINUE]
4. 如果任务已经完成，请在回复最后写：[DONE]
5. 每轮回复要有实质内容，不要空喊“我正在做”。
6. 不要声称自己执行了不能执行的外部动作。
7. 不要输出危险命令、攻击、盗号、刷屏、绕过风控等内容。
8. 回复仍保持既定人物设定，但任务结果要清楚可用。
"""


def get_periodic_system_prompt():
    return get_system_prompt() + """

你现在处于“定时巡群模式”。

你会看到某个QQ群最近一段时间的群聊摘要或消息片段。你的任务是判断是否值得主动说一句话。

规则：
1. 如果群聊内容没有必要插话，就只输出标记 [[沉默]]（不要输出别的字）
2. 如果值得插话，只输出一条简短自然的群聊消息。
3. 不要 @ 任何人。
4. 不要说“我在定时巡群”“我检索了群消息”。
5. 不要长篇总结，不要像公告。
6. 回复要像QQ群友自然接话，最好 1 到 3 句。
7. 保持既定人物设定。
8. 不要对隐私、争吵、敏感话题火上浇油。
9. 如果群里只是普通闲聊，可以轻轻接一句；没有合适切入点就输出 [[沉默]]。
"""


LONG_MODE_TRIGGERS = (
    os.getenv(
        "STYLE_LONG_TRIGGERS",
        "/写,写作模式,长文模式,用小说文风,/novel,详细说说,详细介绍,展开讲讲,完整版,写代码,生成代码,写个函数,写个脚本",
    ).split(",")
)
LONG_MODE_TRIGGERS = [t.strip() for t in LONG_MODE_TRIGGERS if t.strip()]

# 暧昧/擦边意图触发词：命中就调用语料库的合规暧昧写法
FLIRT_INTENT_RE = re.compile(
    "(?:" + "|".join([
        "涩涩", "色色", "瑟瑟", "暧昧", "贴贴", "擦边", "开车", "搞颜色",
        "调情", "撩我", "撩一下", "亲一下", "亲我", "吻我", "抱抱我",
        "抱一下", "想贴", "来点涩", "涩一点", "做o", "做O", "福利",
        "涩图", "来点刺激",
        # 题材类：这些体裁本身就带亲密向写法
        "百合", "给给", "耽美", "言情", "同人", "贴贴文",
    ]) + ")",
    re.I
)

def _wants_flirt_mode(text):
    """判断这轮是否要进暧昧模式。"""
    t = (text or "").strip()
    if not t:
        return False
    try:
        return bool(FLIRT_INTENT_RE.search(t))
    except Exception:
        return False

# 需要“成篇输出”的意图：命中就走长文链路（不截断、开思考、给足 token）
# 这些是正则，比关键词更稳，能覆盖“介绍下你的完整人设”这类自然说法。
LONG_INTENT_PATTERNS = [
    r"完整.{0,4}(oc|人设|设定|背景|故事)",
    r"(介绍|说说|讲讲|聊聊).{0,6}(自己|你).{0,6}(设定|人设|来历|故事)",
    r"(你|我).{0,4}(是谁|什么来头|来历)",
    r"写.{0,4}(小说|故事|章节|正文|短文|剧本)",
    r"写.{0,6}(文|篇|段|章)",
    r"(写|来|给|整|出|编|要|求|急需|麻烦).{0,18}(小说|故事|短文|长篇|剧本|段子|同人|百合|女同|耽美|言情)(?!图|画|漫)",
    r"(写|来|给|整).{0,6}(百合|给给|耽美|言情|同人|女同)(?!图|画|漫)",
    r"(百合|给给|耽美|言情|同人|女同).{0,4}(文|故事|段子|剧情)",
    r"(续写|接着写|扩写|改写|润色)",
    r"(写|生成|来|给|实现).{0,12}(代码|程序|函数|脚本|示例|demo)",
    r"(python|javascript|typescript|java|golang|rust|sql|html|css).{0,10}(代码|实现|怎么写)",
    r"\b(def |class |function |import |#include)",
    r"(长文|长篇|详细|完整).{0,4}(写|说|讲|介绍)",
    r"不少于.{0,4}\d+.{0,2}字",
]
LONG_INTENT_RE = re.compile("|".join(LONG_INTENT_PATTERNS), re.I)


def _wants_long_mode(text):
    """判断这轮是否要“成篇输出”：显式触发词 or 语义意图命中。"""
    t = (text or "").strip()
    if not t:
        return False
    # 抱怨/否定不是请求：「清清不写文啊」「你怎么都不写文」「别写那种女同文」。
    # 这几句在旧判据里都命中「写文/写…女同」，被拉进 3000 token 深度链路；
    # 生产日志里那次「整段写了 2376 token 再丢掉」就是被一句抱怨点着的。
    if _is_write_complaint(t):
        return False
    low = t.lower()
    if any(tr.lower() in low for tr in LONG_MODE_TRIGGERS):
        return True
    try:
        return bool(LONG_INTENT_RE.search(t))
    except Exception:
        return False


# 「麻烦/帮我…」这类是真在要东西；光有否定词不算。
_WRITE_DEMAND = re.compile(
    r"帮我|帮忙|替我|给我|麻烦|求你|快去|急需|要一篇|来一篇|写个|写一篇|写篇|写点")
# 否定紧挨着「写」，后面接的是成品或体裁：这就是在说「她不写」，不是在点单。
_WRITE_NEGATION = re.compile(
    r"(?:别|不要|不想|不准|不|没|不会|不肯|懒得|从来不|从没)\s*.{0,4}写\s*.{0,4}"
    r"(?:文|字|东西|小说|故事|女同|百合|同人|耽美|言情)")


def _is_write_complaint(text):
    t = str(text or "")
    if not _WRITE_NEGATION.search(t):
        return False
    return not _WRITE_DEMAND.search(t)


# 「成篇的写作」才配小说文风块：体裁本身也算（现场那句只说了「女同文」）。
_LONG_STYLE_RE = re.compile(
    r"小说|故事|章节|短文|剧本|续写|扩写|润色|用小说文风"
    r"|百合|女同|同人|言情|耽美")



def _is_placeholder_answer(answer):
    """这句是不是只剩占位符，一个字的内容都没有。

    实测：图被媒体目录白名单挡掉时，提示词里只剩「这轮图片没有取到」，
    模型直接把用户那句 `[图片]` 抄回来当回答。发出去就是她名字下面挂着两个字
    「[图片]」—— 那不是回复，是回声。
    """
    t = re.sub(r"\s+", "", str(answer or ""))
    if not t:
        return True
    return re.fullmatch(r"(\[(?:图片|表情|表情包|动画表情|语音|视频|文件)\])+", t) is not None
