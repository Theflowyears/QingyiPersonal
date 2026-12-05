"""A single late attempt for an unanswered short conversation turn."""

import asyncio
import re
import time

from reply_policy import is_degraded_reply
from reply_text import _is_silence


LIMIT_SECONDS = 60.0
ATTEMPT_SECONDS = 8.0
_NO_REPLY = re.compile(r"(?:算了[，,]\s*)?(?:别回了|不用回了?|先别回|不要回复|不用回复|不用回答了)[。！!，,~～]*")


def valid_time(ingress, *, now=None):
    return (time.monotonic() if now is None else now) <= ingress + LIMIT_SECONDS


def usable(answer):
    return not (_is_silence(answer) or is_degraded_reply(answer))


def declined(text):
    return bool(_NO_REPLY.fullmatch(str(text or "").strip()))


def group_topic_live(rows, message_id, sequence, speaker):
    if message_id is None or not any(str(row.get("message_id")) == str(message_id) for row in rows):
        return False
    for row in rows:
        if int(row.get("seq") or 0) <= sequence:
            continue
        if str(row.get("reply_to")) == str(message_id):
            return False
        if row.get("is_bot"):
            if str(row.get("target_uid") or "") == str(speaker):
                return False
        elif str(row.get("user_id") or "") == str(speaker):
            return False
    return True


async def once(ingress, generate, still_live, deliver):
    if not valid_time(ingress) or not still_live():
        return "cancelled"
    await asyncio.sleep(max(0.0, ingress + 3.0 - time.monotonic()))
    if not valid_time(ingress) or not still_live():
        return "cancelled"
    remaining = min(ATTEMPT_SECONDS, ingress + LIMIT_SECONDS - time.monotonic())
    try:
        answer = await asyncio.wait_for(generate(remaining), timeout=remaining)
    except (TimeoutError, OSError):
        return "unavailable"
    if not usable(answer):
        return "unavailable"
    if not valid_time(ingress) or not still_live():
        return "cancelled"
    return "accepted" if await deliver(answer) else "unconfirmed"
