# -*- coding: utf-8 -*-
"""Holistic message relay ('传话筒') across QQ private and directed group chat.

Resolves target recipients safely from member/friend memory, gathers relationship
context (affection scores, member notes, persona facts, and configured relationship
notes), asks the model to holistically decide accept/refuse/clarify, and delivers
the private message through the host's outbox-verified sender.
"""
import hashlib
import json
import os
import re
import time

import affection
import member_memory
import safe_store

_PENDING_TTL_S = 300.0
_DEDUPE_WINDOW_S = 1800.0
_TARGET_COOLDOWN_S = 60.0
_PENDING_RELAYS: dict[str, dict] = {}

_NEGATIVE_GUARD = re.compile(
    r"(?:别|不要|不用|先别|千万别|没让你|谁让你)(?:给|跟|向|找|帮)|"
    r"我(?:刚|已经|早就)(?:跟|给|告诉)|"
    r"(?:帮我|替我)(?:查|画|算|翻译|润色|总结|找图)"
)

_RELAY_PATTERNS = (
    re.compile(
        r"(?:帮我|替我|请帮我|麻烦帮我|能不能帮我|可以帮我|麻烦|帮忙|去)\s*"
        r"(?:给|跟|向|对|找|小窗|私聊)?\s*"
        r"(?P<target>[^\s，,。！？!?：:]{1,14}?)\s*"
        r"(?:带(?:个|一)?(?:句)?话|传(?:个|一)?(?:句)?话|转告(?:一声|一下)?|转达(?:一声|一下)?|"
        r"说(?:一声|一下|一句)|告诉(?:他|她|TA)?|发(?:个|条)?(?:消息|私聊|小窗)|"
        r"说(?=[：:，,\s]|今晚|明天|今天|早点|晚点|别|不|我|你|他|她))\s*"
        r"[，,：:、]?\s*(?P<content>.*)\Z",
        re.S,
    ),
    re.compile(
        r"(?:给|跟|向)\s*"
        r"(?P<target>[^\s，,。！？!?：:]{1,14}?)\s*"
        r"(?:带(?:个|一)?(?:句)?话|传(?:个|一)?(?:句)?话|转告(?:一声|一下)?|转达(?:一声|一下)?)\s*"
        r"[，,：:、]?\s*(?P<content>.*)\Z",
        re.S,
    ),
)

_CONFIRM_RE = re.compile(
    r"^(?:去吧|传吧|发吧|快去|好呀?去吧|帮帮忙[么嘛呀啊]?|拜托啦?|就这么说|发过去吧|就按这个说)[。！!~～]*$"
)

_STRIP_LEAD_VERB = re.compile(r"^(?:说|问|讲|让|叫|通知|告诉(?:他|她|TA)?)[：:，,\s]*")


def _day_key(now=None) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime((now or time.time()) + 8 * 3600))


def _ledger_file() -> str:
    return os.path.join(os.getenv("DATA_DIR", "./data"), "persona", "relay_ledger.json")


def _load_ledger() -> dict:
    try:
        if os.path.isfile(_ledger_file()):
            with open(_ledger_file(), encoding="utf-8") as f:
                data = json.load(f) or {}
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {"days": {}, "records": []}


def _save_ledger(data: dict) -> None:
    safe_store.atomic_write_json(_ledger_file(), data)


def _strip_bot_prefix(text: str, bot_names=()) -> str:
    body = str(text or "").strip()
    if bot_names:
        escaped = "|".join(re.escape(str(n)) for n in bot_names if str(n).strip())
        if escaped:
            body = re.sub(rf"^(?:{escaped})[，,：:\s]+", "", body)
    return body.strip()


def store_pending(sender_uid: str, *, target_raw: str, content: str,
                  target_uid: str = "", target_name: str = "") -> None:
    """Remember an incomplete or pending relay request for a short follow-up turn."""
    _PENDING_RELAYS[str(sender_uid)] = {
        "ts": time.time(),
        "target_raw": str(target_raw or "").strip(),
        "content": str(content or "").strip(),
        "target_uid": str(target_uid or "").strip(),
        "target_name": str(target_name or "").strip(),
    }


def get_pending(sender_uid: str) -> dict | None:
    row = _PENDING_RELAYS.get(str(sender_uid))
    if not isinstance(row, dict):
        return None
    if (time.time() - float(row.get("ts") or 0)) > _PENDING_TTL_S:
        _PENDING_RELAYS.pop(str(sender_uid), None)
        return None
    return row


def clear_pending(sender_uid: str) -> None:
    _PENDING_RELAYS.pop(str(sender_uid), None)


def detect_request(text: str, recent_history=(), *, sender_uid: str = "",
                   bot_names=()) -> dict | None:
    """Detect whether the user is asking the bot to relay a message to someone."""
    raw = str(text or "").strip()
    if not raw or len(raw) > 360:
        return None
    cleaned = _strip_bot_prefix(raw, bot_names=bot_names)
    if not cleaned or _NEGATIVE_GUARD.search(cleaned):
        return None

    for pat in _RELAY_PATTERNS:
        m = pat.match(cleaned)
        if not m:
            continue
        target_raw = re.sub(r"[的吧呀啊呢]+$", "", m.group("target").strip())
        content = _STRIP_LEAD_VERB.sub("", m.group("content").strip()).strip("“”\"「」 ")
        if not target_raw or target_raw in ("我", "你", "自己", "大家", "所有人", "全群"):
            continue
        return {
            "target_raw": target_raw,
            "content": content,
            "confirmed": False,
        }

    if sender_uid and _CONFIRM_RE.fullmatch(cleaned):
        pending = get_pending(sender_uid)
        if pending and pending.get("target_raw") and pending.get("content"):
            return {
                "target_raw": pending["target_raw"],
                "content": pending["content"],
                "target_uid": pending.get("target_uid", ""),
                "target_name": pending.get("target_name", ""),
                "confirmed": True,
            }
    return None


def _all_member_entries() -> list[dict]:
    data = member_memory._load() or {}
    entries = []
    for gid, users in data.items():
        if not isinstance(users, dict):
            continue
        for uid, info in users.items():
            if not isinstance(info, dict):
                continue
            entries.append({
                "group_id": str(gid),
                "uid": str(uid),
                "call": str(info.get("call") or "").strip(),
                "nick": str(info.get("nick") or "").strip(),
                "notes": str(info.get("notes") or "").strip(),
            })
    return entries


def resolve_target(raw_name: str, *, sender_uid: str, group_id=None,
                   friends=None, master_qq_ids=(), master_display_name: str = "",
                   bot_qq_uid: str = "") -> dict:
    """Resolve a target recipient name to a unique QQ user ID without guessing."""
    name = str(raw_name or "").strip()
    if not name:
        return {"ok": False, "reason": "unknown", "candidates": []}

    friend_map: dict[str, dict] = {}
    if friends is not None:
        for f in friends:
            if isinstance(f, dict):
                uid = str(f.get("user_id") or "").strip()
                if uid:
                    friend_map[uid] = f
            else:
                uid = str(f or "").strip()
                if uid:
                    friend_map[uid] = {"user_id": uid}

    def _finish(uid: str, label: str) -> dict:
        uid = str(uid).strip()
        if uid == str(sender_uid):
            return {"ok": False, "reason": "self", "uid": uid, "name": label}
        if bot_qq_uid and uid == str(bot_qq_uid):
            return {"ok": False, "reason": "bot", "uid": uid, "name": label}
        if friends is not None and len(friend_map) > 0 and uid not in friend_map:
            return {"ok": False, "reason": "not_friend", "uid": uid, "name": label}
        return {"ok": True, "uid": uid, "name": label}

    # Master aliases
    master_ids = [str(x).strip() for x in (master_qq_ids or ()) if str(x).strip()]
    if master_ids and name in {"主人", master_display_name.strip()}:
        return _finish(master_ids[0], master_display_name.strip() or name)

    # Pure QQ number or explicit bot UID
    if (bot_qq_uid and name == str(bot_qq_uid)) or re.fullmatch(r"\d{5,13}", name):
        return _finish(name, affection.get_nick(name) or name)

    entries = _all_member_entries()
    # Prefer current group first, then all groups
    ordered = sorted(entries, key=lambda r: (0 if group_id and r["group_id"] == str(group_id) else 1))

    exact_calls: dict[str, str] = {}
    exact_nicks: dict[str, str] = {}
    sub_matches: dict[str, str] = {}

    for row in ordered:
        uid = row["uid"]
        call = row["call"]
        nick = row["nick"]
        if call and call == name:
            exact_calls.setdefault(uid, call)
        elif nick and nick == name:
            exact_nicks.setdefault(uid, call or nick)
        elif (call and name in call) or (nick and len(name) >= 2 and name in nick):
            sub_matches.setdefault(uid, call or nick)

    affection._load_nicks()
    for uid, nick in affection._nicks.items():
        uid_s = str(uid)
        nick_s = str(nick or "").strip()
        if not nick_s:
            continue
        if nick_s == name:
            exact_nicks.setdefault(uid_s, nick_s)
        elif len(name) >= 2 and name in nick_s:
            sub_matches.setdefault(uid_s, nick_s)

    for uid, f in friend_map.items():
        for label in (str(f.get("remark") or "").strip(), str(f.get("nickname") or "").strip()):
            if not label:
                continue
            if label == name:
                exact_nicks.setdefault(uid, label)
            elif len(name) >= 2 and name in label:
                sub_matches.setdefault(uid, label)

    for pool in (exact_calls, exact_nicks, sub_matches):
        if len(pool) == 1:
            uid, label = next(iter(pool.items()))
            return _finish(uid, label)
        if len(pool) > 1:
            return {
                "ok": False,
                "reason": "ambiguous",
                "candidates": [{"uid": k, "name": v} for k, v in pool.items()],
            }

    return {"ok": False, "reason": "unknown", "candidates": []}


def _sender_display(sender_uid: str, sender_nick: str, group_id=None,
                    master_qq_ids=(), master_display_name: str = "") -> str:
    if group_id:
        p = member_memory.get(group_id, sender_uid) or {}
        if p.get("call"):
            return str(p["call"])
    for row in _all_member_entries():
        if row["uid"] == str(sender_uid) and row["call"]:
            return row["call"]
    if str(sender_uid) in {str(x) for x in (master_qq_ids or ())}:
        return master_display_name or sender_nick or "主人"
    return sender_nick or affection.get_nick(sender_uid) or ("QQ" + str(sender_uid))


def _member_notes_for(uid: str, group_id=None) -> str:
    entries = _all_member_entries()
    ordered = sorted(entries, key=lambda r: (0 if group_id and r["group_id"] == str(group_id) else 1))
    for row in ordered:
        if row["uid"] == str(uid) and row["notes"]:
            return row["notes"][:260]
    return ""


def build_relationship_context(sender_uid: str, sender_name: str,
                               target_uid: str, target_name: str,
                               *, group_id=None) -> str:
    """Gather affection, member notes, persona facts, and configured relationship notes."""
    lines = []
    s_score = affection.get(sender_uid)
    t_score = affection.get(target_uid)
    lines.append(f"请求传话人：{sender_name}（好感度 {round(s_score)}，档位 {affection.tier(s_score)}）")
    lines.append(f"目标收信人：{target_name}（好感度 {round(t_score)}，档位 {affection.tier(t_score)}）")

    s_notes = _member_notes_for(sender_uid, group_id)
    t_notes = _member_notes_for(target_uid, group_id)
    if s_notes:
        lines.append(f"关于{sender_name}的印象：{s_notes}")
    if t_notes:
        lines.append(f"关于{target_name}的印象：{t_notes}")

    rel_env = os.getenv("RELATIONSHIP_NOTES", "").strip()
    if rel_env:
        parts = [p.strip() for p in re.split(r"[;\n；]+", rel_env) if p.strip()]
        relevant = [p for p in parts if sender_name in p or target_name in p]
        if relevant:
            lines.append("已知人际关系：" + "；".join(relevant))

    try:
        import persona_store
        c = persona_store.conn()
        q_rows = c.execute(
            "SELECT text FROM memory WHERE (text LIKE ? OR text LIKE ?) ORDER BY ts DESC LIMIT 6",
            (f"%{sender_name}%", f"%{target_name}%"),
        ).fetchall()
        mem_bits = [str(r[0])[:100] for r in q_rows if r and r[0]]
        if mem_bits:
            lines.append("相关记忆片段：" + " | ".join(mem_bits[:4]))
    except Exception:
        pass

    return "\n".join(lines)


def _check_limits(sender_uid: str, target_uid: str, content: str, *, now=None) -> str:
    now = float(time.time() if now is None else now)
    max_per_day = int(os.getenv("RELAY_MAX_PER_DAY", "6"))
    ledger = _load_ledger()
    day = _day_key(now)
    day_counts = (ledger.get("days") or {}).get(day) or {}
    if int(day_counts.get(str(sender_uid), 0)) >= max_per_day:
        return "rate_limit"

    digest = hashlib.sha256(f"{sender_uid}|{target_uid}|{content.strip()}".encode("utf-8")).hexdigest()[:16]
    for rec in reversed(ledger.get("records") or []):
        ts = float(rec.get("ts") or 0)
        if rec.get("sender_uid") == str(sender_uid) and rec.get("target_uid") == str(target_uid):
            if (now - ts) < _TARGET_COOLDOWN_S:
                return "cooldown"
            if rec.get("digest") == digest and (now - ts) < _DEDUPE_WINDOW_S:
                return "duplicate"
    return ""


def _record_delivery(sender_uid: str, target_uid: str, content: str, *, now=None) -> None:
    now = float(time.time() if now is None else now)
    ledger = _load_ledger()
    day = _day_key(now)
    days = ledger.setdefault("days", {})
    # Keep only recent 7 days of counters
    for old_day in list(days.keys()):
        if old_day != day and len(days) > 7:
            days.pop(old_day, None)
    day_counts = days.setdefault(day, {})
    day_counts[str(sender_uid)] = int(day_counts.get(str(sender_uid), 0)) + 1

    digest = hashlib.sha256(f"{sender_uid}|{target_uid}|{content.strip()}".encode("utf-8")).hexdigest()[:16]
    records = list(ledger.get("records") or [])[-80:]
    records.append({
        "ts": now,
        "sender_uid": str(sender_uid),
        "target_uid": str(target_uid),
        "digest": digest,
    })
    ledger["records"] = records
    _save_ledger(ledger)


def _extract_json(raw: str) -> dict | None:
    txt = str(raw or "").strip()
    if not txt:
        return None
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.I | re.S).strip()
    start = txt.find("{")
    end = txt.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        obj = json.loads(txt[start:end + 1])
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


def _strip_controls(text: str) -> str:
    return re.sub(r"\[\[[^\]]*\]\]", "", str(text or "")).strip()


async def evaluate_relay(call_model, *, system_prompt: str, sender_name: str,
                         target_name: str, content: str, rel_context: str) -> dict:
    """Ask the persona model to judge whether and how to relay the message."""
    instruction = (
        "有人想请你帮忙当「传话筒」给另一位群友发私聊。\n"
        "请结合你们之间的关系、记忆、双方好感度，以及要带的话本身，像真人一样做综合判断。\n"
        "判断原则：\n"
        "1. 如果是明确的情侣或非常亲密的关系，只要不是恶意伤害/造谣/极度过界的话，通常可以帮忙传（可在回复发信人时顺嘴打趣几句）。\n"
        "2. 如果是普通群友或非情侣的跨关系传话，绝不能一刀切：如果内容正常友好、约玩、关心或小玩笑，可以酌情传；如果带有挑拨、阴阳怪气、骚扰、冒犯、强人所难或让你背锅的内容，可以委婉或傲娇地拒绝，或者先问清楚缘由。\n"
        "3. 如果对方没说清要带什么话，选 clarify 问清楚。\n"
        "4. 若决定帮忙传话（accept），dm_text 必须清楚写明是「谁」托你带的话、原意是什么，绝不能冒充提问者本人说话，也不要用 [[...]] 控制标记。\n\n"
        '请只输出严格 JSON：{"decision":"accept|refuse|clarify","reason":"简短原因","dm_text":"发给收信人的私聊内容（仅accept需要）","sender_reply":"当场回复传话请求人的话"}'
    )
    user_msg = (
        f"请求人：{sender_name}\n"
        f"目标收信人：{target_name}\n"
        f"要传的话：{content or '（未说明具体内容）'}\n\n"
        f"关系与印象参考：\n{rel_context}"
    )
    msgs = [
        {"role": "system", "content": f"{system_prompt}\n\n{instruction}"},
        {"role": "user", "content": user_msg},
    ]
    try:
        raw = await call_model(msgs, max_tokens=260, timeout=12, chat_fast=True, internal=True)
    except Exception as exc:
        print(f"[传话筒] 判断调用失败 {type(exc).__name__}", flush=True)
        return {
            "decision": "clarify",
            "reason": "model_unavailable",
            "dm_text": "",
            "sender_reply": f"唔，刚才走神没想好怎么替你跟{target_name}说，你再说一遍好不好？",
        }

    parsed = _extract_json(raw)
    if not parsed:
        return {
            "decision": "clarify",
            "reason": "unparsed_decision",
            "dm_text": "",
            "sender_reply": f"等等，你想让本鱼怎么跟{target_name}说来着？讲具体点嘛。",
        }

    decision = str(parsed.get("decision") or "clarify").strip().lower()
    if decision not in ("accept", "refuse", "clarify"):
        decision = "clarify"
    dm_text = _strip_controls(parsed.get("dm_text") or "")
    sender_reply = _strip_controls(parsed.get("sender_reply") or "")
    reason = str(parsed.get("reason") or "").strip()[:60]

    if decision == "accept":
        if not dm_text:
            dm_text = f"{sender_name}让我给你带句话：{content}"
        elif sender_name not in dm_text:
            dm_text = f"（{sender_name}托我跟你说）{dm_text}"
        if not sender_reply:
            sender_reply = f"好啦，我去小窗跟{target_name}说一声。"
    elif decision == "refuse":
        if not sender_reply:
            sender_reply = f"这句我不太想替你去跟{target_name}说，你自己发嘛。"
    else:
        if not sender_reply:
            sender_reply = f"你想让我给{target_name}带什么话呀？说清楚点嘛。"

    return {
        "decision": decision,
        "reason": reason,
        "dm_text": dm_text,
        "sender_reply": sender_reply,
    }


async def handle_relay(
    ws,
    *,
    text: str,
    sender_uid: str,
    sender_nick: str,
    group_id,
    recent_history=(),
    call_model,
    send_private_fn,
    consent_blocks_fn=None,
    get_friends_fn=None,
    system_prompt: str = "",
    master_qq_ids=(),
    master_display_name: str = "",
    bot_qq_uid: str = "",
    bot_names=(),
    record_target_history_fn=None,
) -> tuple[bool, str]:
    """Detect, judge, and execute a relay request. Returns (handled, sender_reply)."""
    req = detect_request(text, recent_history, sender_uid=str(sender_uid), bot_names=bot_names)
    if not req:
        return False, ""

    target_raw = req["target_raw"]
    content = req["content"]

    friends = None
    if callable(get_friends_fn):
        try:
            got = await get_friends_fn()
            if got:
                friends = got
        except Exception:
            friends = None

    resolved = resolve_target(
        target_raw,
        sender_uid=str(sender_uid),
        group_id=group_id,
        friends=friends,
        master_qq_ids=master_qq_ids,
        master_display_name=master_display_name,
        bot_qq_uid=bot_qq_uid,
    )
    if not resolved.get("ok"):
        reason = resolved.get("reason")
        if reason == "self":
            return True, "你自己跟自己说还要我传话呀？"
        if reason == "bot":
            return True, "就在我跟前呢，直接跟我说就行啦。"
        if reason == "not_friend":
            return True, f"我跟{resolved.get('name') or target_raw}好像还没加好友，小窗发不过去呐。"
        if reason == "ambiguous":
            names = "、".join(c["name"] for c in (resolved.get("candidates") or [])[:4])
            return True, f"叫「{target_raw}」的好像不止一个（{names}），你指哪位呀？"
        return True, f"我一时没对上「{target_raw}」是谁，要不把称呼或 QQ 号说准一点？"

    target_uid = resolved["uid"]
    target_name = resolved["name"]
    sender_name = _sender_display(
        str(sender_uid), sender_nick, group_id=group_id,
        master_qq_ids=master_qq_ids, master_display_name=master_display_name,
    )

    if not content:
        store_pending(str(sender_uid), target_raw=target_raw, content="",
                      target_uid=target_uid, target_name=target_name)
        return True, f"行呀，要我帮{sender_name}给{target_name}带什么话？你说具体点。"

    if callable(consent_blocks_fn) and consent_blocks_fn(target_uid, "send_private_msg"):
        print(f"[传话筒] 同意边界拒绝 target={target_uid}", flush=True)
        return True, f"{target_name}那边之前定过不让随便私聊打扰，这次不能替你发过去。"

    limit_hit = _check_limits(str(sender_uid), target_uid, content)
    if limit_hit == "rate_limit":
        return True, "今天替你跑了好几趟腿啦，歇会儿再传吧。"
    if limit_hit == "cooldown":
        return True, f"我刚给{target_name}传过话呢，稍等一分钟再发吧。"
    if limit_hit == "duplicate":
        return True, f"这句我刚才已经替你发给{target_name}啦，不用重复传。"

    rel_context = build_relationship_context(
        str(sender_uid), sender_name, target_uid, target_name, group_id=group_id,
    )
    verdict = await evaluate_relay(
        call_model,
        system_prompt=system_prompt,
        sender_name=sender_name,
        target_name=target_name,
        content=content,
        rel_context=rel_context,
    )
    decision = verdict["decision"]
    print(f"[传话筒] from={sender_name}({sender_uid}) to={target_name}({target_uid}) decision={decision} reason={verdict.get('reason','')}", flush=True)

    if decision != "accept":
        if decision == "clarify":
            store_pending(str(sender_uid), target_raw=target_raw, content=content,
                          target_uid=target_uid, target_name=target_name)
        else:
            clear_pending(str(sender_uid))
        return True, verdict["sender_reply"]

    clear_pending(str(sender_uid))
    lkey = "relay:%s:%s:%s" % (
        sender_uid, target_uid,
        hashlib.sha256(f"{time.time():.0f}|{content}".encode("utf-8")).hexdigest()[:12],
    )
    accepted = False
    try:
        accepted = bool(await send_private_fn(
            ws,
            target_uid,
            verdict["dm_text"],
            reason=f"传话筒：{sender_name}->{target_name}",
            logical_key=lkey,
        ))
    except Exception as exc:
        print(f"[传话筒] 私聊投递异常 {type(exc).__name__}", flush=True)
        accepted = False

    if not accepted:
        return True, f"唔，我刚想给{target_name}发小窗，但消息没递出去，可能对端没通。"

    _record_delivery(str(sender_uid), target_uid, content)
    if callable(record_target_history_fn):
        try:
            record_target_history_fn(target_uid, verdict["dm_text"])
        except Exception:
            pass
    return True, verdict["sender_reply"]
