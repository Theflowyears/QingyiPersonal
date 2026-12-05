# -*- coding: utf-8 -*-
"""从真实对话事件投影话题、指代与命题归属；不写入人格或认知账本。"""
import re
import time

from group_thread import (
    ACTIVITY as _ACTIVITY,
    COSPLAY as _COSPLAY,
    GROUP_SCHEDULE_CUE,
    conflicts as _thread_conflicts,
    fallback as _thread_fallback,
    open_schedule as open_group_schedule,
    render_support as _thread_support,
    resolve_group_thread,
)

GROUP_WINDOW_SIZE = 30

_CORRECTION = re.compile(
    r"我没(?:说|讲|要|有|让|叫)|我什么时候(?:说|讲|要)|别乱说|谁说的"
    r"|你(?:冤枉|错怪|误会)我|我不是那个意思|我明明(?:只是|就是|在|是)"
    r"|那不是(?:你|清漪)|不是你(?:刚才|刚刚)?(?:说|讲)|你刚才不是说|你在嫌")
_CLAIMS = (
    ("complain_hot", re.compile(r"热得离谱|嫌热|好热|太热了|热死了|(?<=说)热(?!度|门|点)|(?<=讲)热(?!度|门|点)"), "很热"),
    ("sunny", re.compile(r"出太阳|放晴|天晴"), "出太阳"),
    ("complain_sun", re.compile(r"嫌晒|讨厌太阳|晒得烦|太阳好烦"), "嫌晒"),
    ("tired", re.compile(r"好累|累死了"), "很累"),
    ("sleepy", re.compile(r"好困|困死了"), "很困"),
)
_DENIAL = re.compile(r"我没(?:说|讲|要)|我什么时候(?:说|讲|要)|我没嫌|我没说热")


def normalize_session(value):
    text = str(value or "").strip()
    if text.startswith("private-user-"):
        return "private:" + text[len("private-user-"):]
    if text.startswith("group-"):
        return "group:" + text[len("group-"):]
    return text


def project_turn(row, session_id="", self_id=""):
    row = row if isinstance(row, dict) else {}
    bot = bool(row.get("is_bot")) or str(row.get("user_id") or "") == str(self_id)
    targets = [str(x) for x in (row.get("at_targets") or []) if str(x or "")]
    target = str(row.get("target_uid") or row.get("reply_to_user") or "")
    if target and target not in targets:
        targets.append(target)
    event_id = str(row.get("event_id") or row.get("message_id") or row.get("seq") or "")
    raw_text = str(row.get("text") or "")
    scope = normalize_session(session_id)
    img_sum = str(row.get("image_summary") or row.get("image_desc") or "").strip()
    has_img = bool(row.get("image_urls") or "[图片]" in raw_text or "[CQ:image" in raw_text)
    return {
        "event_id": event_id, "message_id": str(row.get("message_id") or ""),
        "session_id": scope,
        "speaker_id": str(self_id or "BOT") if bot else str(row.get("user_id") or ""),
        "speaker_role": "assistant" if bot else "human",
        "speaker_name": str(row.get("nickname") or row.get("nick") or row.get("speaker_name") or ""),
        "occurred_at": row.get("ts"), "recorded_at": row.get("recorded_at") or row.get("ts"),
        "reply_to_message_id": str(row.get("reply_to") or ""),
        "reply_to_event_id": "", "addressee_ids": targets,
        "subject_ids": [], "text": raw_text,
        "image_summary": img_sum,
        "has_images": has_img,
        "visibility": "group" if scope.startswith("group:") else "private",
        "source_kind": "experienced" if bot else "reported",
        "delivery_status": row.get("delivery_status") or ("accepted" if bot else None),
        "seq": row.get("seq"),
    }


def extract_claims(turn):
    claims = []
    text = turn.get("text", "")
    for predicate, pattern, value in _CLAIMS:
        match = pattern.search(text)
        if not match:
            continue
        holder = turn['speaker_id']
        quoted = bool(re.search(r'你(?:刚才|刚刚|之前)?(?:说|讲)|你在', text))
        if quoted and len(turn.get('addressee_ids') or []) == 1:
            holder = turn['addressee_ids'][0]
        claims.append({"claim_id": "%s:%s" % (turn["event_id"], predicate),
                       "source_event_id": turn["event_id"], "holder_id": holder,
                       "subject_id": "", "predicate": predicate, "value": value,
                       "polarity": "negative" if _DENIAL.search(text) else "positive_assertion",
                       "modality": "quoted" if quoted else "uttered", "resolution_status": "supported_as_utterance",
                       "quote_span": {"start": match.start(), "end": match.end(),
                                      "text": match.group(0)}})
    return claims


def _topics(turns, session_id):
    import text_tokens
    topics=[]
    assignments={}
    for turn in turns:
        terms=set(x for x in text_tokens.tokens(turn['text']) if len(x)>=2)
        reply_topic=assignments.get(turn.get('reply_to_event_id'))
        ranked=[]
        for topic in topics:
            overlap=len(terms & topic['terms']) / max(1,min(len(terms),len(topic['terms'])))
            elapsed=max(0,float(turn.get('occurred_at') or 0)-float(topic.get('last_active_at') or 0))
            if reply_topic==topic['topic_id'] or (overlap>=0.25 and elapsed<=1800):
                ranked.append((5 if reply_topic==topic['topic_id'] else 2*overlap,topic))
        if ranked:
            topic=max(ranked,key=lambda x:x[0])[1]
        else:
            topic={'topic_id':'topic:'+session_id+':'+turn['event_id'],'terms':set(),
                   'event_ids':[],'participant_ids':[],'last_active_at':0}
            topics.append(topic)
        topic['terms'].update(terms)
        topic['event_ids'].append(turn['event_id'])
        if turn['speaker_id'] not in topic['participant_ids']:
            topic['participant_ids'].append(turn['speaker_id'])
        topic['last_active_at']=turn.get('occurred_at') or 0
        assignments[turn['event_id']]=topic['topic_id']
    return topics, assignments


def for_group_reply(group_id, rows, text, *, speaker_id, speaker_nick, seq=None, aliases=None):
    """Freeze the last 30 group events at the selected message."""
    rows = list(rows)
    target_index = next((
        index for index in range(len(rows) - 1, -1, -1)
        if not rows[index].get("is_bot")
        and str(rows[index].get("user_id") or "") == str(speaker_id or "")
        and (str(rows[index].get("seq")) == str(seq) if seq is not None
             else str(rows[index].get("text") or "") == str(text))
    ), None)
    if target_index is not None:
        target = rows[target_index]
        rows = rows[max(0, target_index + 1 - GROUP_WINDOW_SIZE):target_index + 1]
    else:
        if seq is not None:
            try:
                limit = int(seq)
                rows = [row for row in rows if str(row.get("seq")).isdigit() and int(row["seq"]) < limit]
            except (TypeError, ValueError):
                rows = []
        rows = rows[-(GROUP_WINDOW_SIZE - 1):]
        target = {"user_id": speaker_id, "nickname": speaker_nick, "text": text,
                  "ts": time.time(), "event_id": "current:" + str(seq or len(rows)),
                  "seq": seq, "is_bot": False, "at_targets": []}
    self_id = str(target.get("self_id") or
                  next((row.get("self_id") for row in reversed(rows) if row.get("self_id")), "BOT"))
    return analyze("group:" + str(group_id), rows, target, self_id=self_id, aliases=aliases)


def for_private_reply(session, history, text, *, speaker_id, speaker_nick, bot_name, version=None):
    """Project the retained private history into the same event view as groups."""
    rows = []
    uid = str(speaker_id or "")
    for index, (role, content) in enumerate(list(history)[-24:], start=1):
        bot = role == "assistant"
        rows.append({
            "seq": index, "event_id": "history:" + str(index),
            "user_id": "BOT" if bot else uid, "nickname": bot_name if bot else speaker_nick,
            "is_bot": bot, "text": str(content), "target_uid": uid if bot else "BOT",
        })
    target = {
        "seq": len(rows) + 1, "event_id": "current:" + str(version if version is not None else len(rows)),
        "user_id": uid, "nickname": speaker_nick, "text": text, "target_uid": "BOT", "is_bot": False,
    }
    return analyze(session, rows, target, self_id="BOT")


_CONTINUITY_WINDOW_SEC = 180.0
_THIRD_PARTY_REF_RE = re.compile(
    r"(?:^|[\s，,])(?:它|牠|这只|那只|这货|那货|这猫|那猫|这狗|那狗|大黄|橘猫|小猫|小狗|主子)"
    r"|摸摸它|揉揉它|rua|好肥|大胖猫|图里|照片里|上面那张|那张图|这张图|视频里"
)


def resolve_focus(turns, current, self_id=""):
    """Determine whether the current group burst refers to an image/third-party subject."""
    sid = str(self_id or "BOT")
    addressees = [str(x) for x in (current.get("addressee_ids") or []) if str(x)]
    addressed_to_bot = sid in addressees

    cur_ts = float(current.get("occurred_at") or 0.0)
    cur_id = str(current.get("event_id") or "")
    window = []
    for t in (turns or []):
        if str(t.get("event_id") or "") == cur_id:
            break
        t_ts = float(t.get("occurred_at") or 0.0)
        if cur_ts > 0 and t_ts > 0 and (cur_ts - t_ts) > _CONTINUITY_WINDOW_SEC:
            continue
        window.append(t)
    window = window[-10:]

    recent_media = None
    for idx in range(len(window) - 1, -1, -1):
        t = window[idx]
        if t.get("speaker_role") == "assistant":
            continue
        if t.get("has_images") or "[图片]" in str(t.get("text") or ""):
            caption = ""
            m_ts = float(t.get("occurred_at") or 0.0)
            m_spk = str(t.get("speaker_id") or "")
            # Same-speaker immediate caption within 25s (e.g. photo -> "好肥的大黄")
            for follow in window[idx + 1:]:
                if str(follow.get("speaker_id") or "") != m_spk:
                    continue
                f_ts = float(follow.get("occurred_at") or 0.0)
                if m_ts > 0 and f_ts > 0 and (f_ts - m_ts) > 25.0:
                    break
                ft = str(follow.get("text") or "").strip()
                if ft and "[图片]" not in ft:
                    caption = ft[:40]
                    break
            recent_media = {
                "event_id": t.get("event_id"),
                "speaker_name": t.get("speaker_name") or m_spk or "群友",
                "image_summary": str(t.get("image_summary") or "").strip(),
                "caption": caption,
            }
            break

    cur_text = str(current.get("text") or "")
    recent_human_texts = " ".join(
        str(t.get("text") or "") for t in window[-5:] if t.get("speaker_role") != "assistant"
    )
    cur_is_media = current.get("has_images") and not re.sub(
        r"\[(?:图片|表情|动画表情)\]|\[CQ:image[^\]]*\]|\s+", "", cur_text)
    short_reaction = len(cur_text.strip(" ！？!?。~～")) <= 4
    has_ref_cue = bool(_THIRD_PARTY_REF_RE.search(cur_text) or
                       (short_reaction and _THIRD_PARTY_REF_RE.search(recent_human_texts)))
    # Active group burst following an image from humans (before any bot turn replied)
    unreplied_media = bool(recent_media and cur_is_media) and not any(
        t.get("speaker_role") == "assistant" for t in window[idx + 1:]
    )
    self_insert_risk = (not addressed_to_bot) and bool(has_ref_cue or unreplied_media)

    summary = ""
    if self_insert_risk:
        if recent_media:
            desc_parts = [p for p in (recent_media.get("image_summary"), recent_media.get("caption")) if p]
            subj = " / ".join(desc_parts) if desc_parts else "刚刚发的图片"
            summary = "群友正在围观 %s 发的图与话题「%s」" % (recent_media["speaker_name"], subj)
        else:
            summary = "群友正在聊第三方对象/图片/宠物（非清漪本人）"

    return {
        "addressed_to_bot": addressed_to_bot,
        "third_party_referent": has_ref_cue,
        "recent_media": recent_media,
        "self_insert_risk": self_insert_risk,
        "focus_summary": summary,
    }


def group_plan_conflict(state, answer):
    plan = state.get("group_plan") or {}
    return _thread_conflicts(plan, answer) if plan else False


def group_plan_fallback(state):
    return _thread_fallback(state["group_plan"])


def analyze(session_id, rows, target, *, self_id="", now=None, aliases=None):
    session_id = normalize_session(session_id)
    rows = list(rows or [])
    raw_pairs = []
    turns = []
    for idx, r in enumerate(rows):
        t = project_turn(r, session_id, self_id)
        if not t["event_id"]:
            t["event_id"] = "row:%d:%s" % (idx, t.get("speaker_id") or "")
        turns.append(t)
        raw_pairs.append((r, t))
    target_projected = next((t for r, t in raw_pairs if r is target), None)
    turns = [r for r in turns if r['speaker_role'] != 'assistant' or r['delivery_status'] == 'accepted']
    by_message = {r['message_id']: r for r in turns if r['message_id']}
    for turn in turns:
        source = by_message.get(turn['reply_to_message_id'])
        if source:
            turn['reply_to_event_id'] = source['event_id']
            if not turn['addressee_ids']:
                turn['addressee_ids'] = [source['speaker_id']]
    by_event = {r['event_id']: r for r in turns if r['event_id']}
    current = target_projected if target_projected is not None else project_turn(target, session_id, self_id)
    if not current["event_id"] and target_projected is not None:
        current = target_projected
    elif not current["event_id"]:
        current["event_id"] = "current:%d" % len(turns)
    current = by_event.get(current['event_id'], current)
    if current["event_id"] not in by_event:
        turns.append(current)
        by_event[current["event_id"]] = current
    if current["reply_to_message_id"] in by_message:
        current["reply_to_event_id"] = by_message[current["reply_to_message_id"]]["event_id"]
    claims = [c for r in turns for c in extract_claims(r)]
    referenced = []
    cursor = current
    seen = set()
    while cursor.get("reply_to_event_id") and cursor["reply_to_event_id"] not in seen:
        eid = cursor["reply_to_event_id"]
        seen.add(eid)
        if eid not in by_event:
            break
        referenced.append(by_event[eid])
        cursor = by_event[eid]
    prior_bot = [r for r in turns if r["speaker_role"] == "assistant"
                 and r["event_id"] != current["event_id"]
                 and r.get("delivery_status") == "accepted"]
    last_bot = prior_bot[-1] if prior_bot else {}
    correction = {"status": "normal", "predicate": "", "holder_id": "",
                  "evidence_event_id": "", "rejected_premise": ""}
    if _CORRECTION.search(current["text"]):
        denied = _DENIAL.search(current["text"])
        own_negative = [c for c in extract_claims(current) if c["polarity"] == "negative"]
        predicate = own_negative[0]["predicate"] if own_negative else ""
        if denied and not predicate:
            tail = current["text"][denied.end():denied.end() + 10]
            predicate = next((p for p, pat, _ in _CLAIMS if pat.search(tail)), "")
        if not predicate:
            tail = current["text"]
            match = re.search(r"你在(.{0,8})", tail)
            if match:
                probe = dict(current, text=match.group(1))
                predicate = next((c["predicate"] for c in extract_claims(probe)), "")
        if not predicate:
            quoted = referenced + ([last_bot] if last_bot else [])
            candidates = [c for r in quoted for c in extract_claims(r)]
            predicate = candidates[0]["predicate"] if candidates else ""
        matches = [c for c in claims if c["predicate"] == predicate
                   and c['modality'] == 'uttered'
                   and c["polarity"] != "negative" and c["source_event_id"] != current["event_id"]]
        own = [c for c in matches if c["holder_id"] == current["speaker_id"]]
        bot = [c for c in matches if c["holder_id"] == str(self_id or "BOT")]
        if own:
            correction.update(status="disputed", predicate=predicate,
                              holder_id=current["speaker_id"],
                              evidence_event_id=own[-1]["source_event_id"])
        elif bot:
            correction.update(status="supported_correction", predicate=predicate,
                              holder_id=bot[-1]["holder_id"],
                              evidence_event_id=bot[0]["source_event_id"],
                              rejected_premise="%s:%s" % (current["speaker_id"], predicate))
        else:
            correction.update(status="ambiguous", predicate=predicate)
    topics, assignments = _topics(turns, session_id)
    chosen=next(t for t in topics if t['topic_id']==assignments[current['event_id']])
    group_plan = (resolve_group_thread(turns, current, self_id=str(self_id or "BOT"), aliases=aliases)
                  if session_id.startswith("group:") and turns[-1] is current else {})
    participants = group_plan.get('participant_ids') or chosen['participant_ids']
    topic_event_ids = group_plan.get('event_ids') or chosen['event_ids']
    # A mistaken older assistant reply can stay visible as context, but its
    # wording must not become new evidence or retrieval terms.
    import text_tokens
    topic_ids = set(topic_event_ids)
    entities = sorted({word for row in turns
                       if row['event_id'] in topic_ids and row['speaker_role'] == 'human'
                       for word in text_tokens.tokens(row['text']) if len(word) >= 2})[:16]
    topic_id=chosen['topic_id']
    focus = resolve_focus(turns, current, self_id=self_id)
    return {"session_id": session_id, "turn": current, "turns": turns, "group_plan": group_plan,
            "self_id": str(self_id or "BOT"),
            "referenced_events": referenced, "last_assistant_turn": last_bot,
            "claims": claims, "correction": correction, "focus": focus,
            'active_topics':[{'topic_id':t['topic_id'],'event_ids':t['event_ids'],
                              'participant_ids':t['participant_ids'],'last_active_at':t['last_active_at']}
                             for t in topics[-4:]],
            "topic": {"topic_id": topic_id, "participant_ids": participants,
                      'event_ids':topic_event_ids,
                      "entities": entities, "last_active_at": now or time.time(),
                      "open_question": current["text"] if current["text"].endswith(("?", "？")) else ""}}


def pack_context(state, *, max_turns=16):
    turns = list(state.get("turns") or [])
    current = state.get("turn") or {}
    cur_id = current.get("event_id")
    required = {cur_id} if cur_id else set()
    required.update(r["event_id"] for r in state.get("referenced_events") or [])
    last = state.get("last_assistant_turn") or {}
    if last.get("event_id"):
        required.add(last["event_id"])

    relevant = set((state.get('topic') or {}).get('event_ids') or [])
    recent = [r for r in turns if r['event_id'] in relevant] if relevant else turns
    recent = recent[-max(0, int(max_turns)):] if max_turns > 0 else []
    selected = {r["event_id"]: r for r in recent}
    for row in turns:
        if row["event_id"] in required:
            selected[row["event_id"]] = row

    # Preserve contiguous short-term group burst (e.g. [photo] -> "好肥的大黄" -> "摸摸它")
    # when topic lexical clustering split adjacent messages apart, up to max_turns.
    if max_turns > len(selected) and cur_id:
        cur_idx = next((i for i, r in enumerate(turns) if r.get("event_id") == cur_id), len(turns) - 1)
        cur_ts = float(current.get("occurred_at") or 0.0)
        for row in reversed(turns[:max(0, cur_idx + 1)]):
            if len(selected) >= int(max_turns):
                break
            eid = row.get("event_id")
            if eid in selected:
                continue
            r_ts = float(row.get("occurred_at") or 0.0)
            if cur_ts > 0 and r_ts > 0:
                if (cur_ts - r_ts) > _CONTINUITY_WINDOW_SEC:
                    break
            elif len(selected) >= min(int(max_turns), 4):
                break
            selected[eid] = row

    return [row for row in turns if row["event_id"] in selected]


def _format_turn_text(turn):
    txt = str(turn.get("text") or "")
    img_sum = str(turn.get("image_summary") or "").strip()
    if img_sum and txt.strip() in ("[图片]", "[动画表情]", "[表情]"):
        return "[图片（%s）]" % img_sum
    if img_sum and "[图片]" in txt and img_sum not in txt:
        return txt.replace("[图片]", "[图片（%s）]" % img_sum, 1)
    return txt


def render_context(state, *, max_turns=16):
    lines = []
    for turn in pack_context(state, max_turns=max_turns):
        name = turn.get("speaker_name") or turn["speaker_id"]
        if turn["speaker_role"] == "assistant":
            name += "（你）"
            if turn["addressee_ids"]:
                name += " → " + ",".join(turn["addressee_ids"])
        stamp = time.strftime("%H:%M:%S", time.localtime(float(turn["occurred_at"]))) if turn.get("occurred_at") else ""
        lines.append("[%s] %s: %s [event=%s,QQ=%s]" %
                     (stamp, name, _format_turn_text(turn), turn["event_id"], turn["speaker_id"]))
    return "\n".join(lines)


def render_dialogue_stream(state, *, max_turns=16):
    """Clean human-readable timeline without internal [event=...,QQ=...] metadata noise."""
    lines = []
    for turn in pack_context(state, max_turns=max_turns):
        name = turn.get("speaker_name") or turn["speaker_id"]
        if turn["speaker_role"] == "assistant":
            name += "（你）"
        stamp = time.strftime("%H:%M:%S", time.localtime(float(turn["occurred_at"]))) if turn.get("occurred_at") else ""
        prefix = ("[%s] " % stamp) if stamp else ""
        lines.append("%s%s: %s" % (prefix, name, _format_turn_text(turn)))
    return "\n".join(lines)


def render_group_window(state, *, full_turns=GROUP_WINDOW_SIZE):
    """Render the same live window for candidate selection and generation."""
    turns = state["turns"][-GROUP_WINDOW_SIZE:]
    current_id = state["turn"]["event_id"]
    names = {turn["speaker_id"]: (turn["speaker_name"] or "群友") for turn in turns
             if turn["speaker_role"] != "assistant"}
    names[state["self_id"]] = "你"
    plan = state.get("group_plan") or {}
    for uid, display in ((plan.get("companion_id"), plan.get("subject")),
                         (plan.get("beneficiary_id"), plan.get("beneficiary"))):
        if uid and display:
            names[uid] = display
    by_id = {turn["event_id"]: turn for turn in turns}
    lines = []
    for position, turn in enumerate(turns):
        speaker = names[turn["speaker_id"]]
        prefix = f"#{turn['seq']} " if turn["seq"] is not None else ""
        if turn["event_id"] == current_id:
            prefix += "【当前】"
        if turn["occurred_at"]:
            elapsed = int(float(state["turn"]["occurred_at"] or 0) - float(turn["occurred_at"]))
            if elapsed >= 60:
                prefix += f"（{elapsed // 60}分钟前）"
        addressees = "、".join(dict.fromkeys(names.get(uid, "另一位群友") for uid in turn["addressee_ids"]))
        quoted = by_id.get(turn["reply_to_event_id"])
        if quoted and quoted["seq"] is not None:
            addressees = f"{addressees}（回 #{quoted['seq']}）"
        body = ("（先前已发过的回复）" if state.get("group_plan") and turn["speaker_role"] == "assistant"
                else " ".join(_format_turn_text(turn).split()))
        cap = 140 if position >= len(turns) - full_turns else 72
        if len(body) > cap and turn["event_id"] != current_id:
            body = body[:cap - 36] + "…" + body[-35:]
        lines.append(f"{prefix}{speaker}{' → ' + addressees if addressees else ''}：{body}")
    if plan.get("cosplay") or (not plan and any(
            _COSPLAY.search(turn["text"]) and _ACTIVITY.search(turn["text"])
            for turn in turns if turn["speaker_role"] == "human")):
        lines.append("活动用语提示：这段对话里的「出 C」是出 cos。")
    return "\n".join(lines)


def render_support(state):
    correction = state.get("correction") or {}
    if correction.get("status") == "supported_correction":
        return ("【本轮事实与纠错 · 高于语气】\n"
                "原事件证明先前表达属于清漪，不属于当前对方。错的是先前的归属。"
                "先承认接反了，再接当前话题；不能继续指责对方理亏，也不能编造对方未表达的观点。"
                "\n证据事件：" + str(correction.get("evidence_event_id") or ""))
    if correction.get("status") == "disputed":
        return ("【本轮事实与纠错 · 高于语气】\n对方否认的内容有其原话支持。"
                "温和说明依据，不盲目认错，也不继续给对方加未表达的动机。")
    if correction.get("status") == "ambiguous":
        return ("【本轮事实与纠错 · 高于语气】\n纠正所指尚不明确。不要认定对方理亏；"
                "必要时只简短确认，不能补造旧发言。")
    plan = state.get("group_plan") or {}
    if plan:
        return "【本轮话题与人物】\n" + _thread_support(plan)
    claims = state.get("claims") or []
    hot = [c for c in claims if c["predicate"] == "complain_hot" and c["polarity"] != "negative"]
    sun = [c for c in claims if c["predicate"] == "sunny"]
    self_actor = (state.get('last_assistant_turn') or {}).get('speaker_id')
    if (hot and sun and hot[-1]['holder_id'] == self_actor
            and sun[-1]['holder_id'] == state['turn']['speaker_id']
            and hot[-1]['holder_id'] != sun[-1]['holder_id']):
        return ("【本轮事实 · 高于语气】嫌热是清漪先前的表达；当前对方只说当地出太阳。"
                "不能推出对方嫌热或嫌晒。回应放晴本身，不把责任推给对方。")
    focus = state.get("focus") or {}
    if focus.get("self_insert_risk") and focus.get("focus_summary"):
        return ("【本轮焦点 · 禁止对号入座】\n"
                + str(focus["focus_summary"])
                + "。\n对方提到的「肥/胖/大黄/可爱/摸摸它」是在说图片或第三方对象，绝对不是在说清漪本人。"
                "不要回「本鱼不胖」「别说我」「条件反射」之类自我防卫的话，直接以群友视角接眼前的话题即可。")
    return ""
