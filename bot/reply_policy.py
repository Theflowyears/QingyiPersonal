# -*- coding: utf-8 -*-
"""Unified recovery wordings and degraded-reply detection across all chat channels.

Replaces scattered hardcoded fallback/error messages across bridge, direct_chat,
response_guards, and model_calls with a single persona-consistent policy.
"""
import random
import threading

from reply_text import _is_silence

NETWORK_ERROR = "这条回复刚才没出来。"
DIRECT_ERROR = NETWORK_ERROR
DIRECT_UNANSWERED = "这句我还没弄明白。"
EMPTY_PRIVATE = "嗯，我在呢。"
UNSUPPORTED_EXPERIENCE = "这事我记不太清了，不乱说。"

_VARIED_POOLS = {
    "network_error": (
        "唔，刚才那句卡在半路没发出来，你再戳我一下嘛。",
        "哎呀，本鱼刚才走神断片了，话溜到嘴边没接住，再说一遍好不好？",
        "咦，这边信号飘了一下没接上，真不是故意装死。",
        "刚刚一瞬间卡壳了，想说的话一滑就没了，再跟我说一句嘛。",
        "唔……水波太晃没听清，刚才那句没攒出来，重来一次？",
    ),
    "unsupported_experience": (
        "这事我没真经历过，就不瞎编糊弄你啦。",
        "唔，这段我其实没亲眼见着，不敢乱说。",
        "这个细节我记不太准了，宁可老实认怂也不胡诌。",
        "这茬我手里没准话，还是听你讲吧。",
    ),
    "direct_unanswered": (
        "这句我一时没绕明白，你换个说法讲讲？",
        "唔，我没太接上你的意思，多说半句提示一下嘛。",
        "刚才没听透你问的点，再点拨本鱼一句？",
        "这个我有点懵，你说的具体是哪一头呀？",
    ),
    "empty_private": (
        "嗯，我在听呢。",
        "我在呢，接着说嘛。",
        "本鱼在线着呢，怎么啦？",
        "听着呢，你讲。",
    ),
}
_VARIED_POOLS["direct_error"] = _VARIED_POOLS["network_error"]

_CANONICAL_TO_KIND = {
    NETWORK_ERROR: "network_error",
    DIRECT_UNANSWERED: "direct_unanswered",
    EMPTY_PRIVATE: "empty_private",
    UNSUPPORTED_EXPERIENCE: "unsupported_experience",
}
_LAST_LOCK = threading.Lock()
_LAST_CHOICE: dict[tuple[str, str], int] = {}

OWED_FAIL_LINES = {
    "divine": "刚才那次没算成，卦没落下来。你要还想要，再说一声我重算。",
    "search": "你说的这个我没查到能对上号的东西，不想编给你，先记着了。",
    "weather": "天气这次没报出来，我不瞎猜数字。要听再说一声。",
}

DEGRADED_MARKERS = (
    # Legacy sentinels (retained so historical/archived drafts remain rejected)
    "我脑子突然卡壳",
    "暂时连接不上模型",
    "出了点小状况",
    "这句我没能答上来",
    "这个我没把握，不瞎说",
    "刚刚走神没接上",
    "这句我一时没接上来",
    # Canonical recovery lines
    NETWORK_ERROR,
    DIRECT_ERROR,
    DIRECT_UNANSWERED,
    UNSUPPORTED_EXPERIENCE,
    *_VARIED_POOLS["network_error"],
    *_VARIED_POOLS["direct_unanswered"],
    *_VARIED_POOLS["unsupported_experience"],
)

_RECOVER_MAP = {
    "network_error": NETWORK_ERROR,
    "direct_error": DIRECT_ERROR,
    "direct_unanswered": DIRECT_UNANSWERED,
    "empty_private": EMPTY_PRIVATE,
    "unsupported_experience": UNSUPPORTED_EXPERIENCE,
}


def _pick_varied(kind: str, scope: str = "") -> str:
    pool = _VARIED_POOLS.get(kind) or ()
    if not pool:
        return _RECOVER_MAP.get(kind, NETWORK_ERROR)
    key = (kind, str(scope or ""))
    with _LAST_LOCK:
        prev = _LAST_CHOICE.get(key)
        indices = [i for i in range(len(pool)) if i != prev] or [0]
        choice = random.choice(indices)
        _LAST_CHOICE[key] = choice
    return pool[choice]


def is_degraded_reply(text) -> bool:
    """Return True if text is empty or matches any known degraded/fallback line."""
    body = str(text or "").strip()
    if not body:
        return True
    return any(marker in body for marker in DEGRADED_MARKERS)


def recover(kind: str, *, intent: str = "", varied: bool = False, scope: str = "") -> str:
    """Return canonical or varied persona-consistent recovery wording for a failure kind."""
    if kind == "owed_failed":
        return OWED_FAIL_LINES.get(intent) or OWED_FAIL_LINES["search"]
    if varied and kind in _VARIED_POOLS:
        return _pick_varied(kind, scope=scope)
    return _RECOVER_MAP.get(kind, NETWORK_ERROR)


def personalize_fallback(text, *, scope: str = "") -> str:
    """Replace a canonical fallback sentinel with a non-repeating in-character line."""
    body = str(text or "").strip()
    kind = _CANONICAL_TO_KIND.get(body)
    if not kind:
        return text
    return recover(kind, varied=True, scope=scope)


def finalize_reply(
    answer,
    *,
    directed: bool = False,
    is_question: bool = False,
    is_private: bool = False,
    allow_silence: bool = True,
) -> tuple[str, str]:
    """Normalize final reply state into `(text, outcome)` without dropping directed asks."""
    raw = str(answer or "")
    if raw.strip() and not _is_silence(raw):
        return raw, "ok"
    if directed and is_question:
        return DIRECT_UNANSWERED, "recovered"
    if is_private and not allow_silence:
        return EMPTY_PRIVATE, "recovered"
    return "[[沉默]]", "silence"
