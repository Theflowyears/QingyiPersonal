"""Group message ingestion, attribution and recent conversation windows."""

import ceylan_runtime
import os
import re
import time
from onebot_message import group_address
from onebot_transport import message_segments
from project_config import BOT_ALL_NAMES
from project_config import BOT_SELF_NAME
from . import delivery as qq_delivery
from . import history as qq_history
from . import settings as qq_settings
from . import vision as qq_vision


def _speaker_names(group_id=None):
    names = {str(x) for x in BOT_ALL_NAMES if x}
    if group_id is not None:
        for m in list(qq_history.group_message_cache.get(str(group_id), []))[-40:]:
            if m.get("nickname"):
                names.add(str(m.get("nickname")))
    return names


def _recent_human_texts(group_id=None, user_key=""):
    if group_id is not None:
        return [str(m.get("text") or "") for m in
                list(qq_history.group_message_cache.get(str(group_id), []))[-12:]
                if not m.get("is_bot")]
    return [str(c or "") for r, c in list(qq_history.histories.get(user_key) or [])[-12:]
            if r == "user"]


async def _quoted_text(quoted_id, *, group_id=None):
    """取被引用那条消息的正文。取不到返回空串。"""
    try:
        import napcat_channel
        if group_id is not None:
            for row in reversed(qq_history.group_message_cache.get(str(group_id), ())):
                if row.get("message_id") is not None and str(row["message_id"]) == str(quoted_id):
                    return str(row.get("text") or "").strip()[:160]
        if quoted_id is None or not napcat_channel.channel.connected:
            return ""
        resp = await napcat_channel.channel.call(
            "get_msg", {"message_id": int(quoted_id)}, timeout=0.6 if group_id is not None else 12.0)
        d = (resp or {}).get("data") or {}
        if group_id is not None and str(d.get("group_id") or "") != str(group_id):
            return ""
        segs = d.get("message") or []
        if isinstance(segs, str):
            return segs.strip()[:160]
        out = []
        for sg in segs:
            if not isinstance(sg, dict):
                continue
            if sg.get("type") == "text":
                out.append(str((sg.get("data") or {}).get("text") or ""))
            elif sg.get("type") == "image":
                out.append("[图片]")
        return "".join(out).strip()[:160]
    except Exception:
        return ""


# 只有图/表情、没有实际文字的消息。这种不用接话——
# 人家丢个表情包，不是开话题，最合适的是不吭声，或者只回个表情。
# 只有「表情/表情包/语音」这种才叫「就发了个东西、没内容可聊」。
# `[图片]` 不在里面：那是真图（截图、照片、游戏结果），她是该看图说话的。
# 以前把 `[图片]` 也当成表情，于是别人发截图她只回一句「图是收到了」——
# 明明看得见（实测文本模型 1 秒就能认出纯色图），却因为被判成表情而不去答。
_STICKER_ONLY = re.compile(r"^[\[（(]?(表情|表情包|动画表情|语音)[\]）)]?$")
_NON_CHAT_ONLY = re.compile(r"^[\[（(]?(聊天记录|卡片消息|视频|文件)[\]）)]?$")


def _is_sticker_only(text, image_urls=None):
    """这条是不是「就一个表情/语音」，没内容可聊。真图不算。"""
    t = str(text or "").strip()
    t = re.sub(r"\s+", "", t)
    if not t:
        return bool(image_urls)
    if _STICKER_ONLY.match(t):
        return True
    # "[表情][表情包]" 这种组合也算；但"图片"要留下
    left = re.sub(r"[\[（(](表情|表情包|动画表情)[\]）)]", "", t)
    return left.strip() == ""


_IMAGE_FOLLOWUP_WINDOW = int(os.getenv("IMAGE_FOLLOWUP_WINDOW_SECONDS", "600"))


def _cold_image(group_id, text, image_urls=None):
    """冷群里的「只有一张图」—— 不去开话题。

    顺序很重要，别写成「先判 sticker 再判图」：
    · 纯表情/语音 → 永远安静（认不认得出都不该接）；
    · 纯图（占位符之外没有文字）→ 只有她刚在这个群说过话才算对话的一部分；
    · 图 + 文字 → 有内容可聊，交给正常链路。
    """
    from . import group_activity as qq_group_activity

    imgs = [u for u in (image_urls or []) if u]
    bare = re.sub(r"\s+", "", str(text or ""))
    if bare and _STICKER_ONLY.match(bare):
        return True
    left = re.sub(r"[\[（(](图片|表情|表情包|动画表情|语音)[\]）)]", "", bare)
    if left.strip():
        return False                    # 还有别的话，不是纯图
    if not imgs:
        return bool(bare)               # 纯表情/语音，没图
    # 到这里就是「纯图无文字」：看她是不是正在这个群里说话
    try:
        st = qq_group_activity._auto_reply_state.get(str(group_id)) or {}
        last = float(st.get("last_reply") or 0)
    except Exception:
        last = 0.0
    return not (last and (time.time() - last) < _IMAGE_FOLLOWUP_WINDOW)


def should_reply(at_me, text):
    if at_me:
        return True
    return any(word in text for word in qq_settings.TRIGGER_WORDS)


def _message_evidence(event, text, image_urls=(), reply_user="", private=False):
    self_id = str(event.get('self_id') or '')
    segments = event.get('message') or []
    at_self = any(seg.get('type') == 'at' and str((seg.get('data') or {}).get('qq')) == self_id
                  for seg in segments if isinstance(seg, dict))
    plain = re.sub(r'\[CQ:[^\]]+\]', '', str(text or '')).lstrip()
    named = any(re.match(r'^' + re.escape(name) + r'(?:[，,：:\s]|你|谢谢|帮|在|$)', plain)
                for name in BOT_ALL_NAMES if name and len(name) >= 2)
    basis = ('private' if private else 'at_self' if at_self else 'reply_to_self'
             if self_id and reply_user == self_id else 'direct_name' if named else 'ambient')
    return {'text': str(text or '')[:200], 'images': len(image_urls),
            'addressed_to_self': basis != 'ambient', 'address_basis': basis,
            'quoted': bool(event.get('quoted') or event.get('is_quote') or event.get('quoted_text')),
            'roleplay': bool(event.get('roleplay') or event.get('is_roleplay'))}


def _note_valence_candidate(event_id, kind, session, text, evidence, at=None):
    """把「发给她的消息」抄进候选账本；只观测，不推进效价状态。"""
    try:
        if (not event_id or not isinstance(evidence, dict)
                or evidence.get("addressed_to_self") is not True):
            return
        import valence_candidates as _vc
        _vc.enqueue(event_id, at=at, session=session, kind=kind,
                    text=text, address_basis=str(evidence.get("address_basis") or ""))
    except Exception as exc:
        print("[效价候选] 登记失败 " + type(exc).__name__, flush=True)


def record_group_message(event, text, image_urls=None, *, address=None):
    from . import group_activity as qq_group_activity

    group_id = str(event.get("group_id", ""))
    user_id = str(event.get("user_id", ""))
    self_id = str(event.get("self_id", ""))

    if not group_id or not user_id or user_id == self_id:
        return

    image_urls = list(image_urls or [])

    text = text.strip()
    if not text and image_urls:
        text = "[图片]"
    if not text:
        return

    if len(text) > 300:
        text = text[:300] + "……"

    nickname = ""
    sender = event.get("sender") or {}
    if isinstance(sender, dict):
        nickname = sender.get("card") or sender.get("nickname") or ""

    ts = time.strftime("%H:%M:%S", time.localtime())
    if address is None:
        address = group_address(event, message_segments(event), qq_history.group_message_cache[group_id])
    reply_id, reply_user, at_targets = address
    qq_history.group_message_seq[group_id] += 1

    qq_history.group_message_cache[group_id].append({
        "seq": qq_history.group_message_seq[group_id],
        "time": ts,
        "ts": time.time(),
        "_ingress_mono": event.get("_ingress_mono"),
        "user_id": user_id,
        "nickname": nickname,
        "text": text,
        "image_urls": image_urls[:qq_settings.MAX_IMAGES_PER_MESSAGE],
        "is_bot": False,
        "message_id": event.get("message_id"),
        "reply_to": reply_id,
        "reply_to_user": reply_user,
        "at_targets": at_targets,
        "self_id": self_id,
    })

    # 图一进来就先看明白，别等她回复完才看。
    # 以前 _describe_image 只在「她要回这条消息」之后调用：别人发一张表情、
    # 她没接话，这张图就永远没有笔记，下一轮上下文里只剩「图片数=1」——
    # 于是「读不懂表情」在群里是必然的，不是模型不会看图。
    if image_urls:
        qq_vision._note_at_ingest(image_urls, "group:" + group_id)

    # 阶段0：她「观察到」的事也要成为事件 —— 没有观察输入，
    # 后面的情感与目标就没有真实依据。按 seq 去重：
    # 同一条群消息会被多条路径看到，不能变成多份证据。
    try:
        import self_model as _sm_ev
        _evidence = _message_evidence(event, text, image_urls, reply_user=reply_user)
        _eid = _sm_ev.record_event(
            "group_message", ts=event.get("time") or time.time(), session="group:" + group_id,
            actor_qq=user_id, visibility="group", payload=_evidence,

            # 去重键优先用 QQ 的 message_id：它才是「同一条消息」的身份。
            # 用本地 seq 不行 —— 重放时 seq 会递增，同一条消息会变成两份证据。
            dedupe=("g:%s:mid:%s" % (group_id, event.get("message_id"))
                    if event.get("message_id") else
                    "g:%s:seq:%d" % (group_id, qq_history.group_message_seq[group_id])))
        _note_valence_candidate(_eid, "group_message", "group:" + group_id, text,
                                _evidence, at=event.get("time") or time.time())
        try:
            import affect_engine as _ae_gm
            _ae_gm.on_message(
                text,
                session="group:" + group_id,
                speaker_id=user_id,
                speaker_nick=nickname,
                addressed_to_self=(_evidence.get("addressed_to_self") is True),
                is_master=(user_id in qq_settings.MASTER_QQ_IDS),
                event_id=str(_eid or ""),
                now=event.get("time"),
            )
        except Exception:
            pass
        # 这条消息就是她接下来那句话的原因。不挂上，事后只能看到一堆
        # 无来由的动作（线上 111 条动作 0 条带证据就是这么来的）。
        import trigger_ledger
        trigger_ledger.note("group:" + group_id, _eid, ts=event.get("time") or time.time())
        # 把事件号也钉在这条缓存行上：后面「她因为谁那句话去干了什么」
        # 全靠这一眼就能对上的对应关系，不必再拿文本去猜。
        try:
            qq_history.group_message_cache[group_id][-1]["event_id"] = _eid
        except Exception:
            pass
        # 群里明确对她说「我喜欢X」也要落地成有证据的信念。
        # 以前只有私聊那条路接了自述摄取，群聊全漏 —— 认知账本里
        # 203 条信念全是 legacy、belief_grounding 永远空就是这么来的。
        _sm_ev.ingest_explicit_belief(_eid)
    except Exception as _ge:
        print("[证据链] 群消息入站记账失败 " + type(_ge).__name__, flush=True)

    # 记进这个人的个人档案（称呼、说过的话），回复他时要用
    try:
        import member_memory
        member_memory.note(group_id, user_id, nickname, text)
    except Exception as _me:
        print("[成员档案] 记录失败 " + str(_me)[:60], flush=True)

    # 有人说话 -> 重置冷场计时（下次随机在 10-30 分钟后才主动开口）
    try:
        qq_group_activity.note_group_human_activity(group_id)
    except Exception as _e:
        print("[冷场计时更新失败] " + type(_e).__name__ + ": " + str(_e)[:80], flush=True)

    print(
        f"[缓存群消息] group={group_id} seq={qq_history.group_message_seq[group_id]} "
        f"user={user_id} nickname={nickname} text={text} images={len(image_urls)}",
        flush=True
    )

    # every 20 human messages persist state
    if qq_history.group_message_seq[group_id] % 20 == 0:
        qq_history.save_periodic_state()


def _addressee_label(group_id, uid):
    """这条消息是回给谁的：优先固定称呼，其次这个人在群里最近用的名字。"""
    uid = str(uid or "").strip()
    if not uid:
        return ""
    try:
        import member_memory as _mmA
        who = str(_mmA.label(group_id, uid) or "").strip()
        if who and who != uid:
            return who
    except Exception:
        pass
    for m in reversed(qq_history.group_message_cache.get(str(group_id), [])):
        if m.get("is_bot") or str(m.get("user_id") or "") != uid:
            continue
        nick = str(m.get("nickname") or "").strip()
        if nick:
            return nick
    return uid


def _cached_line(m, group_id):
    """一条缓存消息 -> 上下文里的一行。

    图能看懂就把意思带上（「[图片：困惑·等答案]」），看不懂才退回「图片数=1」——
    后者她接不住，等于没看见。两个上下文构建函数共用这一份，别再各写一遍。
    """
    is_bot = bool(m.get("is_bot", False))
    if is_bot:
        # 【关键】用「你」而不是「清漪」。
        # 机器人的昵称/显示名/人设名可能不同，叫法一多，看到"清漪: ..."
        # 就不认那是自己说的，转头还否认一遍（"啧，漏嘴了"）。
        name = BOT_SELF_NAME + "（你）"
        # 还要写清是回给谁的。现场：她对主人说了句「笨蛋主人……刚怼完阿甲」，
        # 阿甲问「什么时候怼我了」，她就把这句算成了对阿甲说的 ——
        # 因为上下文里她自己那行只有「你」，没有任何收件人。
        tgt = str(m.get("target_uid") or "")
        if tgt:
            who = _addressee_label(group_id, tgt)
            if who and who != BOT_SELF_NAME and who not in BOT_ALL_NAMES:
                name = BOT_SELF_NAME + "（你 → %s）" % who
    else:
        try:
            import member_memory as _mmL
            name = _mmL.label(group_id, m.get("user_id"), m.get("nickname"))
        except Exception:
            name = m.get("nickname") or m.get("user_id")
    text = m.get("text", "")
    ts = m.get("time", "")
    msg_images = list(m.get("image_urls") or [])
    image_note = ""
    if msg_images:
        mean = ""
        try:
            import vision_notes as _vnC
            for u in msg_images:
                n = _vnC.note_for(u, scene="group", session="group:"+str(group_id))
                mean = _vnC.card_line(n) if n else ""
                if mean:
                    break
        except Exception:
            mean = ""
        if mean:
            # 意思只放旁注，绝不塞进「他说的那句话」里。塞进去的形态（[图片：…]）
            # 和她能说的话长得一模一样，模型会照着抄一遍当回复发出去 —— 19:24 事故。
            image_note = " （图：%s）" % mean
        else:
            image_note = " 图片数=%d" % len(msg_images)
    return "[%s] %s: %s%s" % (ts, name, text, image_note)


def build_group_recent_text(group_id, limit=80, only_new=False):
    group_id = str(group_id)
    msgs = list(qq_history.group_message_cache.get(group_id, []))

    if only_new:
        last_seq = qq_history.group_last_periodic_seq.get(group_id, 0)
        msgs = [m for m in msgs if int(m.get("seq", 0)) > last_seq]

    msgs = msgs[-limit:]

    lines = []
    max_seq = qq_history.group_last_periodic_seq.get(group_id, 0)
    human_new_count = 0
    image_urls = []

    for m in msgs:
        seq = int(m.get("seq", 0))
        max_seq = max(max_seq, seq)

        is_bot = bool(m.get("is_bot", False))
        if not is_bot:
            human_new_count += 1

        text = m.get("text", "")
        msg_images = list(m.get("image_urls") or [])
        lines.append(_cached_line(m, group_id))

        # 只收近期的图。老图混进来会让她对着几天前的表情包说话，非常突兀。
        _mts = float(m.get("ts") or 0)
        _is_fresh = (not _mts) or (time.time() - _mts <= qq_settings.RECENT_IMAGE_MAX_AGE_SECONDS)
        if _is_fresh:
            for url in msg_images:
                if url:
                    image_urls.append(url)

    return "\n".join(lines), max_seq, len(msgs), human_new_count, image_urls


def build_group_context_text(group_id, limit=40):
    group_id = str(group_id)
    msgs = list(qq_history.group_message_cache.get(group_id, []))[-limit:]

    lines = []

    for m in msgs:
        is_bot = bool(m.get("is_bot", False))
        text = m.get("text", "")
        msg_images = list(m.get("image_urls") or [])
        lines.append(_cached_line(m, group_id))

    return "\n".join(lines)


@ceylan_runtime.guard(None)
def record_bot_group_message(group_id, text, target_uid=""):
    from . import group_activity as qq_group_activity

    group_id = str(group_id)
    text = (text or "").strip()

    if not group_id or not text:
        return

    if len(text) > 300:
        text = text[:300] + "……"

    ts = time.strftime("%H:%M:%S", time.localtime())

    qq_history.group_message_seq[group_id] += 1

    qq_history.group_message_cache[group_id].append({
        "seq": qq_history.group_message_seq[group_id],
        "time": ts,
        "user_id": "BOT",
        "nickname": BOT_SELF_NAME,
        "text": text,
        "ts": time.time(),
        "image_urls": [],
        "is_bot": True,
        "target_uid": str(target_uid or ""),
        "target_seq": int(qq_delivery._TURN_CONTEXT.get().get("seq") or 0),
    })

    print(
        f"[缓存机器人消息] group={group_id} seq={qq_history.group_message_seq[group_id]} text={text}",
        flush=True
    )

    # ── 她说了算：不管走哪条发送路径（普通/引用回复/连发），
    # 只要这句话里有好感数字，就落盘。以前钩子挂在 send_group_msg 上，
    # 引用回复走的是 reply_group_msg，直接绕过去了，所以一直没生效。
    try:
        import affection as _af_rec
        # 把「这条是回给谁的」传进去：她的「就加一分吧」要落到具体那个人头上，
        # 不能只在有人刚问过「好感」时才算数。
        _af_r = _af_rec.apply_self_any(text, uid=str(target_uid or "") or None,
                                       aliases=qq_group_activity._group_aliases(group_id),
                                       turn_id=qq_delivery._affection_turn(group_id, target_uid))
        if _af_r:
            print("[好感·自述] uid=%s %s（%s）" % (
                _af_r.get("uid", "?"),
                ('%+.1f' % _af_r["delta"]) if _af_r.get("delta") else '确认',
                _af_r.get("said") or ""), flush=True)
    except Exception:
        pass

    qq_delivery._record_delivered("group-" + group_id, text)
    qq_history.save_periodic_state()
