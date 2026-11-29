# -*- coding: utf-8 -*-
"""Unified recovery wordings and degraded-reply detection across all chat channels.

Replaces scattered hardcoded fallback/error messages across bridge, direct_chat,
response_guards, and model_calls with a single persona-consistent policy.
"""
from reply_text import _is_silence

NETWORK_ERROR = "这条回复刚才没出来。"
DIRECT_ERROR = NETWORK_ERROR
DIRECT_UNANSWERED = "这句我还没弄明白。"
EMPTY_PRIVATE = "嗯，我在呢。"
UNSUPPORTED_EXPERIENCE = "这事我记不太清了，不乱说。"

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
)

_RECOVER_MAP = {
    "network_error": NETWORK_ERROR,
    "direct_error": DIRECT_ERROR,
    "direct_unanswered": DIRECT_UNANSWERED,
    "empty_private": EMPTY_PRIVATE,
    "unsupported_experience": UNSUPPORTED_EXPERIENCE,
}


def is_degraded_reply(text) -> bool:
    """Return True if text is empty or matches any known degraded/fallback line."""
    body = str(text or "").strip()
    if not body:
        return True
    return any(marker in body for marker in DEGRADED_MARKERS)


def recover(kind: str, *, intent: str = "") -> str:
    """Return canonical persona-consistent recovery wording for a failure kind."""
    if kind == "owed_failed":
        return OWED_FAIL_LINES.get(intent) or OWED_FAIL_LINES["search"]
    return _RECOVER_MAP.get(kind, NETWORK_ERROR)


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
