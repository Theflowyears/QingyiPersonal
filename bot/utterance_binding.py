# -*- coding: utf-8 -*-
"""U01 原句归属绑定：把「谁说、对谁说、说谁」拆成三个槽位。

为什么要有它
------------
生产样本里有一类反复出现的错误，不是语气问题，是**主语问题**：

    11-16  助手：哼，本鱼在你身上装了监控。
    11-17  阿衍：又装监控
           助手：哼，差点就信了。

「差点就信了」把「装了监控」当成**对方提出的主张**在怀疑。可这句话从头到尾
是她自己说的，对方只是在复述。同一类错误还有「酸奶」链：她自己先说楼下换了
新口味，几轮之后却变成「等你拆开了再夸」，把拆封义务推给对方。

根因不是模型笨，而是提示词里「谁说的」从来没有结构化过：整段对话是一串
`role=user/assistant` 的文本，助手自己的断言和用户的断言在语义上没有区别，
模型只能靠语气猜，猜错就变成主客倒转。

本模块只做一件事：**给一句话算出 (speaker, addressee, subject) 和它的出处**。
它不判断该不该回、不生成话术、不写任何账本 —— 判定仍归 conversation_plan。

三条硬边界（与 Ripple/self_model 的只读范式一致）：
1. 纯函数、无 IO：只吃调用方传入的 turn 列表，不读文件、不连库。
2. 引用跨度必须逐字存在于原句：找不到就是找不到，标 unknown，不猜。
3. 结论带置信度与依据，供上层「有疑虑就别说」；不做不可回退的改写。
"""
import re
import unicodedata

BOT = "BOT"

# ── 归因动词：谁在主张「这句话是谁说的」 ───────────────────
# 设计要点：这些词只在**本轮用户话**里出现，才说明她在纠正归属；
# 出现在助手自己的句子里只是普通的引用，不构成倒转。
_USER_ATTRIBUTES_TO_BOT = (
    re.compile(r"(?:是|明明|本来就|可不就是|还不是)\s*你(?:自己)?(?:说|讲)"),
    re.compile(r"你(?:自己)?(?:刚才|刚刚|之前)?(?:说|讲)过"),
    re.compile(r"你(?:先|自己先)说的"),
)
# 助手句子里出现这些，说明它把某个主张记到了对方头上（可能是错的）
_BOT_ATTRIBUTES_TO_USER = (
    re.compile(r"你(?:刚才|刚刚)?(?:说|讲|夸)的(?:那么|这么)?"),
    re.compile(r"(?:是|明明)你说的"),
    re.compile(r"你夸的"),
)

# 纠正/质疑动作：说明这一轮在谈「归属」而不是谈内容
_CORRECTION_HINTS = re.compile(
    r"差点(?:就)?信|我才没|我没说|别乱讲|是你说的|又是我|明明是你|你自己说的"
    r"|别赖我|栽赃|甩锅")

# 语气词与话语标记：算 claim core 前剔掉，否则两句都会因为「呀/啊/呢」而相似
_NOISE = re.compile(
    r"[的了吧呢啊呀嘛哦噢喔诶欸哎唉哼啧啧嘿哈嗯]"
    r"|差点就信|差点信|才不是|不是|没有|真的吗|这样|那么|这么")
# 复述时常被加/减的副词，不承载命题，匹配前先剥掉
_ADVERBS = re.compile(r"^[又还再就也都才可倒]+|[又还再就也都才可倒]+$")
_PUNCT = re.compile(r"[\s，。！？、；：,.!?;:~～…—\-—\"'“”‘’()（）\[\]【】]+")


def _nfkc(text):
    return unicodedata.normalize("NFKC", str(text or ""))


def normalize(text):
    """只做归一化与去标点，不改写用词（改写会破坏逐字引用的可核性）。"""
    return _PUNCT.sub("", _nfkc(text))


def claim_core(text):
    """剥掉归因短语与语气词，留下「在主张什么」。

    「是你说的」→ 空串：这是纯归因句，本身不携带命题。
    「本鱼在你身上装了监控」→ 「本鱼在你身上装监控」。
    """
    body = normalize(text)
    for pattern in _USER_ATTRIBUTES_TO_BOT + _BOT_ATTRIBUTES_TO_USER:
        body = pattern.sub("", body)
    body = _NOISE.sub("", body)
    return _ADVERBS.sub("", body).strip()


def _grams(text, sizes=(2, 3, 4)):
    """汉字二元/三元/四元组集合。不引第二套分词器。"""
    out = set()
    for size in sizes:
        for index in range(0, max(0, len(text) - size + 1)):
            out.add(text[index:index + size])
    return out


def containment(small, big):
    """small 有多少落在 big 里（0–1）。空集返回 0，绝不默认 1。"""
    if not small or not big:
        return 0.0
    return len(small & big) / float(len(small))


def utterance_kind(text):
    """这句话是被主张的事实、玩笑、还是提问。

    只做浅层判据：够用即可，判不出就 unknown —— 上层对 unknown 的处理是
    「不给强断言」，不是「当事实」。
    """
    body = normalize(text)
    if not body:
        return "unknown"
    if re.search(r"[?？]|吗|呢|么|啥|什么|哪儿|哪里|怎么|为什么|多少|是不是|有没有",
                 _nfkc(text)):
        return "question"
    if re.search(r"逗你|骗你|开玩笑|玩笑|装(?:了)?监控|逗|逗你玩|唬你", body):
        return "joke"
    if len(body) >= 2:
        return "assertion"
    return "unknown"


def find_quote_span(quote, source_text):
    """引用跨度必须逐字存在于原句。返回 (start, end) 或 None。"""
    if not quote or not source_text:
        return None
    index = str(source_text).find(str(quote))
    if index < 0:
        return None
    return {"start": index, "end": index + len(str(quote)), "text": str(quote)}


def detect_attribution(text):
    """本轮这句话在做什么归属动作：'to_bot' / 'to_user' / ''。"""
    raw = _nfkc(text)
    if any(pattern.search(raw) for pattern in _USER_ATTRIBUTES_TO_BOT):
        return "to_bot"
    if any(pattern.search(raw) for pattern in _BOT_ATTRIBUTES_TO_USER):
        return "to_user"
    return ""


def is_correction_turn(text):
    """这一轮是不是在纠正归属（而不是继续聊内容）。"""
    return bool(_CORRECTION_HINTS.search(_nfkc(text)))


def _iter_turns(turns):
    """容错读取 turn 列表：兼容 dict 与对象，统一成 (event_id, speaker, text, at)。"""
    for turn in turns or ():
        if isinstance(turn, dict):
            yield (str(turn.get("event_id") or turn.get("id") or ""),
                   str(turn.get("speaker_id") or turn.get("user_id") or ""),
                   str(turn.get("text") or turn.get("content") or ""),
                   float(turn.get("at") or turn.get("ts") or 0.0))
        else:
            yield (str(getattr(turn, "event_id", "") or ""),
                   str(getattr(turn, "speaker_id", "") or ""),
                   str(getattr(turn, "text", "") or ""),
                   float(getattr(turn, "at", 0.0) or 0.0))


def bind(speaker_id, text, *, addressee_ids=(), subject_ids=(), kind=None,
         quote=None, quote_source=None, delivery="accepted", event_id=""):
    """构造一条 UtteranceBinding。

    `subject_ids` 是「这句话在说谁」，与 `addressee_ids`（对谁说）必须分开 ——
    「阿甲八抽出货」的收件人是阿甲，但说话人可能是别人。
    """
    span = find_quote_span(quote, quote_source) if quote else None
    return {
        "event_id": str(event_id or ""),
        "speaker_id": str(speaker_id or ""),
        "addressee_ids": [str(x) for x in (addressee_ids or ()) if str(x)],
        "subject_ids": [str(x) for x in (subject_ids or ()) if str(x)],
        "utterance_kind": kind or utterance_kind(text),
        "text": str(text or ""),
        "quote_span": span,
        "delivery_status": str(delivery or "accepted"),
        # 引用与原句对不上时显式记下来：上层据此降低置信度，而不是当没看见。
        "quote_unverified": bool(quote) and span is None,
    }


def _longest_common(core, source):
    """core 与 source 的最长公共子串（逐字引用必须是真子串，不能拿 n-gram 冒充）。"""
    if not core or not source:
        return ""
    best = ""
    for start in range(len(core)):
        for end in range(len(core), start + len(best), -1):
            piece = core[start:end]
            if piece in source:
                best = piece
                break
    return best


def _chars(text):
    return set(normalize(text))


def similarity(core, text):
    """复述相似度（0–1）：字符包含 / 最长公共子串 / n-gram 包含，取三者最大。

    为什么不能只用 n-gram：原文「装了监控」、复述「又装监控」中间差一个字，
    二元组「装监」两边都不成立，打分只有 0.167 —— 会漏掉真实复述。
    字符级与最长公共子串对增删字更稳。
    """
    if not core or not text:
        return 0.0
    a, b = normalize(core), normalize(text)
    if not a or not b:
        return 0.0
    by_lcs = len(_longest_common(a, b)) / float(len(a))
    by_char = len(_chars(a) & _chars(b)) / float(len(_chars(a)))
    by_gram = containment(_grams(a), _grams(b))
    return max(by_lcs, by_char, by_gram)


def find_proposition_owner(text, turns, self_id=BOT, *, min_score=0.5, lookback=8):
    """这段主张最早是谁说的。

    返回 dict：
        owner          'bot' | 'user' | 'unknown'
        event_id       命中的那条 turn（可能为空）
        span           命中的原句片段（逐字存在于 matched_text）
        score          0–1 置信度
        basis          'echo'（复述命中）| 'attribution'（归因句）| 'none'

    典型用途（监控梗）：
        用户「又装监控」→ owner='bot'，因为这句话最早出自她自己。
    这时上层不得让助手说「差点信了你」，而应承认这是自己的梗。
    """
    raw = _nfkc(text)
    core = claim_core(raw)
    grams = _grams(core)
    recent = list(_iter_turns(turns))[-max(1, int(lookback)):]

    # 本轮自己不能当自己的出处：否则「又装监控」会匹配到用户刚发的这句，
    # 得出 owner='user' —— 恰好是要避免的那个错误。
    current_norm = normalize(raw)
    if recent and normalize(recent[-1][2]) == current_norm:
        recent = recent[:-1]

    # ① 命题本身能对上：用户复述了某句原话
    if len(core) >= 2 and grams:
        best = None
        for event_id, speaker, turn_text, _at in reversed(recent):
            score = similarity(core, turn_text)
            if score >= min_score and (best is None or score > best[0]):
                best = (score, event_id, speaker, turn_text)
        if best:
            score, event_id, speaker, turn_text = best
            owner = "bot" if speaker == self_id else "user"
            span = _longest_common(core, normalize(turn_text))
            return {
                "owner": owner,
                "event_id": event_id,
                "span": span,
                "score": round(score, 4),
                "basis": "echo",
                "matched_text": turn_text,
            }

    # ② 纯归因句（「是你说的」）：命题不在本轮，去上文找她记错的那半句。
    #    优先返回真的含「你说的/你夸的」的那条，而不是最近一条 bot 发言。
    attribution = detect_attribution(raw)
    if attribution == "to_bot":
        fallback = None
        for event_id, speaker, turn_text, _at in reversed(recent):
            if speaker != self_id:
                continue
            match = None
            for pattern in _BOT_ATTRIBUTES_TO_USER:
                match = pattern.search(_nfkc(turn_text))
                if match:
                    break
            if match:
                return {
                    "owner": "bot",
                    "event_id": event_id,
                    "span": match.group(0),
                    "score": 0.8,
                    "basis": "attribution",
                    "matched_text": turn_text,
                    "bot_credited_user": True,
                }
            if fallback is None:
                fallback = (event_id, turn_text)
        if fallback:
            return {
                "owner": "bot",
                "event_id": fallback[0],
                "span": "",
                "score": 0.6,
                "basis": "attribution",
                "matched_text": fallback[1],
                "bot_credited_user": False,
            }

    return {"owner": "unknown", "event_id": "", "span": "",
            "score": 0.0, "basis": "none", "matched_text": ""}


def attribution_issue(user_text, planned_text, turns, self_id=BOT):
    """发送前最后一道：候选回复有没有把「她自己说的」算到对方头上。

    判据只有两个，都成立才报警：
      1. 这一轮讨论的命题最早出自她自己（复述命中或纯归因句）；
      2. 候选回复里出现了「怀疑对方主张」的说法（信你/你骗/糊弄/栽赃）。

    注意：不要求本轮出现「是你说的」这类显式纠正词。监控梗那一轮用户只说了
    「又装监控」三个字，纠正意图是隐含的 —— 若把显式词当门槛，最该拦的一轮
    反而漏过去。
    """
    owner = find_proposition_owner(user_text, turns, self_id)
    if owner.get("owner") != "bot":
        return None
    body = _nfkc(planned_text)
    if not re.search(r"差点.{0,2}信|信你|你骗|糊弄|栽赃|别赖|赖我"
                     r"|你(?:自己)?说(?:过|的)|明明是你", body):
        return None
    return {
        "code": "attribution_reversed",
        "detail": "该主张最早出自助手自己，候选却在怀疑对方",
        "source_claim_event_id": owner.get("event_id", ""),
        "source_text": str(owner.get("matched_text", ""))[:60],
        "action": "acknowledge_own_claim",
    }
