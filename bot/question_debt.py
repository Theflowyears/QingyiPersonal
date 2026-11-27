# -*- coding: utf-8 -*-
"""U02 QuestionDebt + 短层套路检测：别再为了第三句盘问同一个人。

为什么要有它
------------
生产样本（附录B B2.3）里有一串很典型的东西：

    阿衍：觉得有趣
    助手：哼，本鱼发呆当然有趣。 / 毕竟脑子里全是没营养的泡泡。 / 那你倒是说说，哪儿有趣？
    阿衍：这样很有趣
    助手：哼，本鱼发呆确实有点东西。 / 那你倒是说说，到底哪儿有趣？

「哪儿有趣」→「到底哪儿有趣」：字面去重（`repeat_reply`）认为这不算重复，
因为它只比整句相似度；可人听起来就是同一句话问了两遍。

问题不在去重算法弱，而在**去重的单位错了**：
比的是「句子像不像」，而真正该管的是「同一个对象、同一个缺失信息，问过没有」。

本模块把追问变成一个带状态的债：
    (对象, 缺失槽位, 问句类型) → 问过几次 / 有没有被回答 / 现在还能不能问

两条硬门（方案 §7.2，缺一不可）
1. **六回复硬上限**：最近 6 条被接受的回复里，同对象同槽位已经问过 → 不许再问。
   时间不能解除这道门。
2. **冷却**：距上次追问至少经过 3 个新用户轮次，或 5 分钟（满足其一即可）。
   两道门都过、且确有新的信息需求，才允许重问。

例外（必须记原因）：用户明确要求再问、对象改变、必要任务澄清、安全确认。

边界：纯函数、只读派生。债从「已接受回复」重建，不写任何账本；
用户只是继续肯定（「这样很有趣」）既不算回答，也不构成再问的许可。
"""
import re
import time

import utterance_binding as ub

# ── 槽位分类 ──────────────────────────────────────
_SLOT_PATTERNS = (
    ("reason", re.compile(r"为什么|为啥|怎么会|原因是|图什么")),
    ("choice", re.compile(r"还是|选哪|哪一个|哪个好")),
    ("confirmation", re.compile(r"是不是|对不对|对吧|真的吗|要不要")),
    ("detail", re.compile(r"哪儿|哪里|哪个|什么|怎么|如何|多少|什么样|说说|讲讲")),
)

# 只是情绪肯定、没填任何槽位的回应
_AFFIRM_ONLY = re.compile(
    r"^(?:嗯+|哦+|啊+|这样|那样|还行|不错|可以|挺好|有意思|有趣|好吧|是的|对|确实|真的)"
    r"[啊呀呢吧嘛哦噢喔诶欸哎]*$")

_QUESTION_PUNCT = re.compile(r"[?？]")

# 重问的合法例外
EXCEPTIONS = ("user_requested", "object_changed", "task_clarification", "safety_check")

HARD_WINDOW = 6          # 六回复硬上限
COOLDOWN_TURNS = 3       # 至少经过 3 个新用户轮次
COOLDOWN_SECONDS = 300   # 或 5 分钟


def question_slot(text):
    """这句话在问哪个槽位。判不出返回 None（不是 ''）。"""
    raw = ub._nfkc(text)
    if not raw:
        return None
    looks_like_question = bool(_QUESTION_PUNCT.search(raw)) or bool(
        re.search(r"吗|呢|么|啥|什么|哪儿|哪里|怎么|为什么|多少|是不是|有没有", raw))
    if not looks_like_question:
        return None
    for slot, pattern in _SLOT_PATTERNS:
        if pattern.search(raw):
            return slot
    return "other"


def question_object(text):
    """这句话问的是哪个对象：剥掉问句词、代词与语气填充后的核心。

    关键是**收敛**：「那你倒是说说，哪儿有趣」和「到底哪儿有趣」必须得到同一个
    对象（「有趣」），否则同槽位重问会因为措辞不同而漏判 —— 那正是要修的场景。
    """
    core = ub.claim_core(text)
    core = re.sub(r"哪儿|哪里|哪个|什么|怎么|如何|多少|为什么|为啥|说说|讲讲|"
                  r"是不是|对不对|对吧|要不要|样子|口味|一句|一下", "", core)
    core = re.sub(r"[那你我他她它们这那就都也还又再]|到底|倒是|究竟", "", core)
    return core.strip("的了")


def extract_question(text, *, event_id="", at=None):
    """从一条**已发出**的回复里提取追问。

    返回 None 表示不是追问（陈述、玩笑、任务正文都不算）。
    """
    slot = question_slot(text)
    if not slot:
        return None
    obj = question_object(text) or ub.normalize(text)[:12]
    return {
        "question_id": "q-" + (str(event_id) or ub.normalize(text)[:16]),
        "source_event_id": str(event_id or ""),
        "object_id": obj,
        "slot": slot,
        "question_type": slot,
        "normalized_question": obj + "|" + slot,
        "asked_at": float(at if at is not None else time.time()),
        "answered_by_event_ids": [],
        "status": "open",
    }


def answered_by(question, user_text):
    """用户的这句话算不算填了这个槽位。

    只做「有没有实content」的判据：纯情绪肯定不算回答，也不算拒绝回答。
    """
    body = ub.normalize(user_text)
    if not body:
        return False
    if _AFFIRM_ONLY.match(body):
        return False
    return len(body) >= 6


def update(question, user_text, *, event_id=""):
    """用用户这一轮更新债的状态，返回**新**对象（不改入参）。"""
    fresh = dict(question)
    fresh["answered_by_event_ids"] = list(question.get("answered_by_event_ids") or [])
    if fresh.get("status") == "open" and answered_by(question, user_text):
        fresh["status"] = "answered"
        if event_id:
            fresh["answered_by_event_ids"].append(str(event_id))
    return fresh


def rebuild(accepted_turns, *, now=None, max_scan=24):
    """从最近的已接受回复重建未结的追问债。可随时丢弃、从历史重算。

    `accepted_turns` 每项需有 event_id / text / at，以及可选的 role。
    """
    debts = []
    for turn in list(accepted_turns or ())[-max(1, int(max_scan)):]:
        if isinstance(turn, dict):
            text = str(turn.get("text") or "")
            event_id = str(turn.get("event_id") or turn.get("id") or "")
            at = float(turn.get("at") or turn.get("ts") or 0.0)
            delivery = str(turn.get("delivery") or "accepted")
        else:
            text = str(getattr(turn, "text", "") or "")
            event_id = str(getattr(turn, "event_id", "") or "")
            at = float(getattr(turn, "at", 0.0) or 0.0)
            delivery = str(getattr(turn, "delivery", "accepted") or "accepted")
        if delivery not in ("accepted", "sent", "ok"):
            continue                     # 未送达/失败的不进债，也不占问句额度
        question = extract_question(text, event_id=event_id, at=at)
        if question:
            debts.append(question)
    return debts


def may_ask(debt, candidate_text, *, recent_replies, user_turns_since=0,
            seconds_since=1e9, reason=""):
    """这一句追问现在能不能发。

    返回 (ok, code, detail)：
        ok=False 时 code ∈ {'same_slot_recent','cooldown','no_question'}
        例外放行时返回 (True, 'exception:<reason>', ...)，调用方必须把 reason 记下来。

    `recent_replies` 是最近的已接受回复文本（最新在末尾）。硬上限看的是**条数**，
    不是时间 —— 连发六条同槽位问句，哪怕中间隔了一小时也不许再问。
    """
    fresh = extract_question(candidate_text)
    if not fresh:
        return True, "not_a_question", "本轮不是追问"
    if reason in EXCEPTIONS:
        return True, "exception:" + reason, "例外重问：" + reason

    key = fresh["normalized_question"]
    window = list(recent_replies or ())[-HARD_WINDOW:]
    for reply in window:
        old = extract_question(reply)
        if old and old["normalized_question"] == key:
            return False, "same_slot_recent", "最近六条回复里问过同对象同槽位"

    if int(user_turns_since) < COOLDOWN_TURNS and float(seconds_since) < COOLDOWN_SECONDS:
        return False, "cooldown", "距上次追问不足 3 个用户轮次且不到 5 分钟"
    return True, "ok", "槽位未问过且冷却已过"


# ── 短层套路检测（§7.3）──────────────────────────────
_OPENER = re.compile(r"^[啧哼唉欸诶哎哦噢喔啊呀嘿哈]{1,3}[，,、]?")
_MOTIF_HINTS = ("监控", "装了", "差点信", "不信你", "盯上你")


def opener_pattern(text):
    """句首语气词结构。不是内容，只是「起手式」。"""
    match = _OPENER.search(ub._nfkc(text))
    return match.group(0) if match else ""


def motif_of(text):
    """这条回复属于哪个套路 motif。返回空串表示没有明显套路。"""
    body = ub.normalize(text)
    hits = [hint for hint in _MOTIF_HINTS if hint in body]
    if hits:
        return "motif:" + hits[0]
    return ""


def motif_repeat(candidate, recent_replies, window=6):
    """短层：同 scope 最近几条回复里，同一个套路是否已经用过。

    返回 (repeated, motif)。只判套路，不判事实 —— 用户要同一个数字时照答，
    那是「相同知识」，必须允许（方案 §7.3 的最后一条）。
    """
    motif = motif_of(candidate)
    if not motif:
        return False, ""
    for reply in list(recent_replies or ())[-max(1, int(window)):]:
        if motif_of(reply) == motif:
            return True, motif
    return False, motif


def avoid_hint(recent_replies, limit=3, window=6):
    """给提示词用的一句话：这轮别重复哪些问法、别再用哪个起手式。

    为什么要有提示侧：后置守卫能删掉重复的追问，但「删掉」和「本来就不说」
    在体验上差很多。方案 §7.3 明确要求预生成计划提供 avoid_repeating，
    后置只保留共享的一次修复预算。这里就是那个提示侧的输入。

    返回空串表示没什么要提醒的（不硬凑）。
    """
    replies = [str(x) for x in (recent_replies or ()) if str(x).strip()][-max(1, int(window)):]
    if not replies:
        return ""
    debts = rebuild([{"text": text, "event_id": "", "at": 0.0} for text in replies])
    objects = []
    for debt in debts:
        name = str(debt.get("object_id") or "").strip()
        if name and name not in objects:
            objects.append(name)

    parts = []
    if objects:
        parts.append("你已经问过、对方没正面答的：%s"
                     % "、".join(objects[:limit]))
        parts.append("别换个说法再问一遍；想接就接对方这句本身")
    openers = [opener_pattern(text) for text in replies[-3:]]
    if len(openers) >= 2 and openers[0] and len(set(openers)) == 1:
        parts.append("起手别再用「%s」" % openers[0])
    return "；".join(parts)


def novelty(text, recent_replies, *, new_information=False):
    """软分：0–1 表示「这话有多旧」。1 = 全新，0 = 完全旧。

    不是安全边界，只用于「换个角度」的建议；new_information=True 时直接判新
    （新数字/新对象/对方明确重问都会走这条路）。
    """
    if new_information:
        return 1.0
    if not recent_replies:
        return 1.0
    core = ub.claim_core(text)
    if not core:
        return 1.0
    worst = 0.0
    for reply in list(recent_replies)[-6:]:
        worst = max(worst, ub.similarity(core, reply))
    repeated, _motif = motif_repeat(text, recent_replies)
    opener_penalty = 0.15 if opener_pattern(text) and any(
        opener_pattern(r) == opener_pattern(text) for r in list(recent_replies)[-3:]) else 0.0
    score = 1.0 - 0.6 * worst - 0.25 * (1.0 if repeated else 0.0) - opener_penalty
    return round(max(0.0, min(1.0, score)), 4)
