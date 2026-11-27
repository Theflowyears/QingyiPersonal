# -*- coding: utf-8 -*-
"""V01 只读回合视图：把「这一轮」结构化，而不是把一坨文本丢给模型。

为什么要有它
------------
`ask_openclaw` 里拼上下文的方式是「按优先级把十几段字符串接起来」。这带来两个
结构性问题，都不是靠再写一段提示词能解决的：

1. **气泡吃掉轮次**。历史按消息条数截断（MAX_HISTORY），她一次回三泡就占掉三个
   名额，真正该记住的「上一轮在说什么」反而被挤掉。方案要求按**完整往返**取，
   一次回复的多条气泡归一个 turn。
2. **当前事实没有承接位**。用户说「我没带钥匙被关在外面」，下一句却在说「快进屋」。
   因为没有一处地方明确写着「对方当前的状态是什么、上一轮我承诺了什么」。

本模块给出两个只读结构：
    TurnEnvelope      —— 这一轮的输入事实（谁、在哪、说了什么、回复谁）
    ConversationView  —— 这一轮可重建的上下文视图（近轮、当前话头、显著原句）

四条硬边界：
1. **只读**：不写 self_model、不写人格账本、不产生新事实。缓存丢了能从历史重建。
2. **可重建**：所有字段都由传入的 turns 派生；不存「她现在的想法」。
3. **不改写原文**：视图里的 text 是原句，气泡合并只做拼接，不改字。
4. **判不出就 unknown**：指代歧义、说话人不明，一律标 unknown，让上层降级而不是猜。
"""
import time

import utterance_binding as ub

BOT = ub.BOT

# 同一次回复的多条气泡，间隔通常 1–6 秒；超过这个窗口就当新一轮。
BUBBLE_GAP_SECONDS = 8.0

_REFERENCE_HINTS = ("这个", "那个", "它", "他", "她", "这事", "那事", "刚才", "上面")


def envelope(scope, speaker_id, text, *,
             event_id="", received_mono=None, event_time=None,
             reply_to_event_id=None, explicit_addressee_ids=(), visibility="private",
             attachments=(), source_event_ids=(), delivery_context="direct",
             turn_epoch=0):
    """构造 TurnEnvelope（方案 §6.2）。

    `received_mono` 用 monotonic 时钟，专供 deadline；`event_time` 是事件语义时间，
    两者不能混用 —— 用墙钟算出来的耗时会被校时和夏令时污染。
    """
    return {
        "turn_id": str(event_id or speaker_id) + ":" + str(int((received_mono or time.monotonic()) * 1000)),
        "scope": str(scope or ""),
        "received_mono": float(received_mono if received_mono is not None else time.monotonic()),
        "event_time": float(event_time if event_time is not None else time.time()),
        "speaker_id": str(speaker_id or ""),
        "reply_to_event_id": str(reply_to_event_id or "") or None,
        "explicit_addressee_ids": [str(x) for x in (explicit_addressee_ids or ()) if str(x)],
        "visibility": str(visibility or "private"),
        "text": str(text or ""),
        "attachments": list(attachments or ()),
        "source_event_ids": [str(x) for x in (source_event_ids or ()) if str(x)],
        "delivery_context": str(delivery_context or "direct"),
        "turn_epoch": int(turn_epoch or 0),
    }


def _iter_turns(turns):
    for turn in turns or ():
        if isinstance(turn, dict):
            yield {
                "event_id": str(turn.get("event_id") or turn.get("id") or ""),
                "speaker_id": str(turn.get("speaker_id") or turn.get("user_id") or ""),
                "text": str(turn.get("text") or turn.get("content") or ""),
                "at": float(turn.get("at") or turn.get("ts") or 0.0),
                "delivery": str(turn.get("delivery") or turn.get("delivery_status") or "accepted"),
                "role": str(turn.get("role") or ""),
            }
        else:
            yield {
                "event_id": str(getattr(turn, "event_id", "") or ""),
                "speaker_id": str(getattr(turn, "speaker_id", "") or ""),
                "text": str(getattr(turn, "text", "") or ""),
                "at": float(getattr(turn, "at", 0.0) or 0.0),
                "delivery": str(getattr(turn, "delivery", "accepted") or "accepted"),
                "role": str(getattr(turn, "role", "") or ""),
            }


def merge_bubbles(turns, gap=BUBBLE_GAP_SECONDS, self_id=BOT):
    """把同一个人连续发出、时间挨得很近的消息并成一个 turn。

    只合并**同一个人**的连续气泡；中间夹了别人说话就断开。
    合并只拼接文本、保留全部 event_id，不改字、不重排。
    """
    merged = []
    for turn in _iter_turns(turns):
        if (merged and merged[-1]["speaker_id"] == turn["speaker_id"]
                and 0 <= (turn["at"] - merged[-1]["at"]) <= gap
                and merged[-1]["at"] > 0 and turn["at"] > 0):
            last = merged[-1]
            last["text"] = (last["text"] + "\n" + turn["text"]).strip()
            last["event_ids"].append(turn["event_id"])
            last["at"] = turn["at"]
        else:
            merged.append({
                "event_id": turn["event_id"],
                "event_ids": [turn["event_id"]],
                "speaker_id": turn["speaker_id"],
                "text": turn["text"],
                "at": turn["at"],
                "delivery": turn["delivery"],
                "role": turn["role"] or ("assistant" if turn["speaker_id"] == self_id else "user"),
            })
    return merged


def _unresolved(text):
    """指代悬空的最小判据：短句 + 指示代词 + 上文没有明确对象。

    只在明显可疑时返回提示码，不做实体消解（那是 Ripple 的事）。
    """
    body = ub.normalize(text)
    if len(body) > 8:
        return []
    return [hint for hint in _REFERENCE_HINTS if hint in body]


def view(turns, self_id=BOT, *, scope="", as_of_event_id="", max_turns=8, now=None):
    """构造 ConversationView（方案 §6.3）。纯函数，不读写任何存储。

    `max_turns` 是**完整往返**数，不是消息条数：调用方应按 2×max_turns 条消息
    取历史，本函数会先合并气泡再截取。
    """
    merged = merge_bubbles(turns, self_id=self_id)[-max(1, int(max_turns)) * 2:]
    participants = {}
    for turn in merged:
        if turn["speaker_id"]:
            participants.setdefault(turn["speaker_id"], {"id": turn["speaker_id"], "call": ""})

    last_bot = next((t for t in reversed(merged) if t["speaker_id"] == self_id), None)
    last_user = next((t for t in reversed(merged) if t["speaker_id"] != self_id), None)

    salient = None
    if last_bot:
        salient = ub.bind(
            last_bot["speaker_id"], last_bot["text"],
            addressee_ids=[last_user["speaker_id"]] if last_user else [],
            subject_ids=[self_id],
            delivery=last_bot["delivery"],
            event_id=last_bot["event_id"])

    active_thread = None
    if last_user:
        core = ub.claim_core(last_user["text"])
        active_thread = {
            "id": "t-" + (last_user["event_id"] or "latest"),
            "object": core[:24],
            "source_ids": [t["event_id"] for t in merged[-2:] if t["event_id"]],
        }

    return {
        "scope": str(scope or ""),
        "as_of_event_id": str(as_of_event_id or (merged[-1]["event_id"] if merged else "")),
        "participants": list(participants.values()),
        "recent_turns": merged,
        "active_thread": active_thread,
        "salient_utterance": salient,
        "unresolved_references": _unresolved(last_user["text"]) if last_user else [],
        "built_at": float(now if now is not None else time.time()),
    }


def exchanges(view_dict, limit=8):
    """按完整往返取最近 N 组：一组 = 一条用户消息 + 其后的助手回复。

    用途是给 prompt 组装一个「按轮不按气泡」的历史窗口。
    """
    turns = list(view_dict.get("recent_turns") or ())
    groups, current = [], []
    for turn in turns:
        current.append(turn)
        if turn.get("role") == "assistant":
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups[-max(1, int(limit)):]


def is_current(turn_epoch, current_epoch):
    """这轮还算不算当前。新消息进来后，旧轮次的候选必须作废，不能补发。"""
    try:
        return int(turn_epoch) >= int(current_epoch)
    except (TypeError, ValueError):
        return False
