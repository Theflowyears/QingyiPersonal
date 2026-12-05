"""QQ outbound delivery, consent, evidence, receipts and multipart replies."""

import asyncio
import ceylan_runtime
import conversation_delivery
import os
import re
import reply_delivery
import time
import uuid
from contextvars import ContextVar
from reply_text import _is_silence
from . import history as qq_history
from . import settings as qq_settings


_TURN_CONTEXT = ContextVar("turn_context", default={})
_PENDING_DELIVERIES = {}
_DELIVERED_IMAGES = {}
_TURN_VERSIONS = {}


def _consent_blocks(recipient, action):
    import self_model
    denied = any(self_model.consent_decision(str(recipient), name) == 'deny'
                 for name in (action, 'send', 'dm' if action == 'send_private_msg' else 'group'))
    if denied:
        print('[同意边界] blocked recipient=%s action=%s' % (recipient, action), flush=True)
    return denied


async def _submit_chat(ws, action, params, action_id="", *, logical_key=None, part=0, parts=1,
                       delivery_payload=None, evidence=None, send_before=None):
    recipient = params.get('user_id') or params.get('group_id') or ''
    if qq_settings.QQ_DRY_RUN or _consent_blocks(recipient, action):
        return False
    params = conversation_delivery.clean_message_params(action, params)
    if params is None:
        return False
    scene = ('private:' if 'user_id' in params else 'group:') + str(recipient)
    evidence = _action_evidence(scene, evidence)
    async def send(verb, payload, **options):
        if send_before is not None and time.monotonic() > send_before:
            return {"status": "failed", "wording": "reply deadline expired before send"}
        return await _chat_response(ws, verb, payload, **options)

    return await conversation_delivery.submit(
        send,
        action, params, scene, evidence, action_id=action_id, logical_key=logical_key,
        part=part, parts=parts, delivery_payload=delivery_payload,
        bind_operation=getattr(ws, "native_text_only", False) is True,
    )


async def _submit_media(ws, action, params, *, topic_qq=None, label='[媒体]'):
    """All chat media uses the same consent, durable claim and receipt boundary."""
    recipient = params.get('user_id') or params.get('group_id')
    private = 'user_id' in params
    if _consent_blocks(recipient, action):
        return False
    if qq_settings.QQ_DRY_RUN:
        print('[DRY-RUN 未发媒体] ' + label, flush=True)
        return False
    scene = ('private:' if private else 'group:') + str(recipient)
    evidence = _action_evidence(scene)
    aid = _record_outbound('dm' if private else 'group', target_qq=str(recipient) if private else '',
                           topic_qq=topic_qq or (str(recipient) if private else ''),
                           visibility='private' if private else 'group', scope=scene,
                           text=label, reason='媒体', evidence=evidence)
    lock = ('private-user-' if private else 'group-') + str(recipient)
    async with ceylan_runtime.conversation_lock('delivery:' + lock):
        return await _submit_chat(ws, action, params, aid, evidence=evidence)


async def _chat_response(ws, action, params, *, operation_key=None):
    from . import transport as qq_transport

    import napcat_channel as nc
    transport = ws
    while getattr(transport, "ws", None) is not None and transport.ws is not transport:
        transport = transport.ws
    options = {}
    if operation_key is not None and getattr(transport, "native_text_only", False) is True:
        options["operation_key"] = operation_key
    if nc.channel.connected and nc.channel.ws is transport:
        return await nc.channel.call(action, params, timeout=15, **options)
    return await qq_transport.onebot_call(ws, action, params, timeout=15, **options)


def _serialized_delivery(group=False):
    def decorate(fn):
        from functools import wraps
        @wraps(fn)
        async def wrapped(ws, *args, **kwargs):
            import inspect
            values = inspect.signature(fn).bind(ws, *args, **kwargs).arguments
            key = ("group-"+str(values["group_id"]) if group
                   else "private-user-"+str(values["user_id"]))
            recipient = values['group_id'] if group else values['user_id']
            if _consent_blocks(recipient, 'send_group_msg' if group else 'send_private_msg'):
                return False
            async with ceylan_runtime.conversation_lock("delivery:"+key):
                return await fn(ws, *args, **kwargs)
        return wrapped
    return decorate


def _already_delivered(key, text):
    pending = _PENDING_DELIVERIES.get(key) or {}
    signal = pending.get('signal') or {}
    if ((signal.get('phase') == 'waiting' or pending.get('repeat_allowed'))
            and not signal.get('delivered')
            and str(text).strip() == str(pending.get('text') or '').strip()):
        return False
    import conversation_plan as cp
    if key.startswith("group-"):
        rows = list(qq_history.group_message_cache.get(key[6:], []))[-30:]
        previous = [str(m.get("text") or "") for m in rows if m.get("is_bot")][-8:]
    else:
        previous = [str(c) for r, c in list(qq_history.histories.get(key) or [])[-14:] if r == "assistant"][-6:]
    return cp.repeat_reply(text, previous)


def _record_delivered(key, text):
    from . import prompting as qq_prompting

    text = str(text or "").strip()
    if not text or _is_silence(text):
        return
    # 写进她记忆的东西必须真的是她说的话。机制残渣一旦落进历史/人格日记，
    # 下一轮就会作为「她自己刚说过的」再喂回去，从此天天复读。
    _raw = text
    try:
        import self_correct as _sc
        text, _dropped = _sc.recordable(text)
        if _dropped:
            print("[自我纠正] 不把机制残渣记成她的话：%r" % _raw[:40], flush=True)
            return
    except Exception:
        pass
    pending = _PENDING_DELIVERIES.get(key) or {}
    pending_text = str(pending.get("text") or "")
    try:
        import persona_growth
        _ev = _scene_events(key)
        persona_growth.note_exchange(key, str(pending.get('user_text') or ''), text,
                                     events=_ev, speaker_id=pending.get("speaker_id", ""),
                                     speaker_name=pending.get("speaker_nick", ""),
                                     target_uid=pending.get("speaker_id", "") if key.startswith("group-") else "BOT",
                                     message_event_id=_ev[0] if _ev else "")
    except Exception as exc:
        print('[人格] accepted journal failed ' + type(exc).__name__, flush=True)
    try:
        import cognition_runtime
        _sess = ("group:" + str(pending.get("group_id"))) if pending.get("group_id") else (
            "private:" + str(pending.get("speaker_id") or "")
        )
        cognition_runtime.capture_turn_commitments_and_goals(
            str(pending.get("user_text") or ""),
            text,
            session=_sess,
            speaker_id=str(pending.get("speaker_id") or ""),
            event_ids=_ev if "_ev" in locals() else (),
        )
    except Exception:
        pass
    rows = qq_history.histories[key]
    if not rows or rows[-1] != ("assistant", text):
        rows.append(("assistant", text))
        qq_history.touch_history(key)
        import history_log as hl
        hl.append(key, "assistant", text)
        qq_history.save_histories()
    if pending_text:
        if pending.get("images"):
            seen = _DELIVERED_IMAGES.setdefault(key, {})
            for ref in pending["images"]:
                seen[str(ref)] = time.time()
            if len(seen) > 16:
                for ref in sorted(seen, key=seen.get)[:-16]:
                    seen.pop(ref, None)
        signal = pending.get("signal") or {}
        signal["delivered"] = True
        accepted = signal.get('accepted')
        if accepted is not None:
            accepted.set()
        signal["text"] = (str(signal.get("sent_text") or "")+"\n"+text).strip()
        signal["sent_text"] = signal["text"]
        if not signal.get("archived"):
            qq_prompting._record_whisper_exchange(key, str(pending.get("user_text") or ""), text,
                                     group_id=pending.get("group_id"), speaker_id=pending.get("speaker_id"))
            signal["archived"] = True
        if text not in pending_text:
            _PENDING_DELIVERIES.pop(key, None)
            return
        rest = pending_text.replace(text, "", 1).strip()
        if rest:
            pending["text"] = rest
        else:
            _PENDING_DELIVERIES.pop(key, None)


def _affection_turn(group_id, user_id):
    if group_id is None:
        key = 'private-user-' + str(user_id)
        return key + ':' + str(_TURN_VERSIONS.get(key, 0))
    seq = _TURN_CONTEXT.get().get('seq')
    if seq is None:
        seq = next((r.get('seq', 0) for r in reversed(list(qq_history.group_message_cache.get(str(group_id), [])))
                    if not r.get('is_bot') and str(r.get('user_id')) == str(user_id)), 0)
    return 'group:' + str(group_id) + ':' + str(seq)


def _af_nick_of(group_id, user_id):
    """从群消息缓存里找这个人的群昵称，好感记忆里用真名。"""
    try:
        rows = qq_history.group_message_cache.get(str(group_id)) or []
        for row in reversed(rows):
            if str(row.get("user_id")) == str(user_id) and row.get("nickname"):
                return str(row.get("nickname"))[:24]
    except Exception:
        pass
    return ""


def _scene_events(session):
    """这个场景里她最近看到、还算是「刚才那阵」的那几件事。

    同一个场景在这份代码里有三种写法（group:123 / group-123 / private-user-123），
    不统一的话同一条消息会被当成两个场景，主动分享和人格整理就取不到依据。
    """
    s = str(session or "")
    if s.startswith("private-user-"):
        s = "private:" + s[len("private-user-"):]
    elif s.startswith("group-"):
        s = "group:" + s[len("group-"):]
    return _action_evidence(s)


def _action_evidence(scene, evidence=None):
    """这条动作的依据。

    调用方明确给了就用它的（主动私聊、后台查证这些没有「刚才那条消息」）；
    没给就从她在这个场景最近看到的几笔里取。取不到就留空 ——
    空着是「她说不出为什么说了这句」，编一条是造假，两者差别很大。
    """
    if evidence is not None:
        import self_model
        return [str(x) for x in evidence if x and self_model.evidence_valid('event', str(x))]
    try:
        import trigger_ledger
        import self_model
        return [eid for eid in trigger_ledger.captured(scene)
                if self_model.evidence_valid('event', eid)]
    except Exception as exc:
        print("[证据链] 取触发事件失败 " + type(exc).__name__, flush=True)
        return []


def _record_outbound(kind, **kw):
    """先在账上记「她要做这件事」，投出去之后再推进状态。

    以前是 record_action(state='submitted') 写在 _submit_chat 之前 ——
    投递失败时动作永远停在「已提交」，账本里就多了几条没发生过的话。
    """
    try:
        import self_model as _sm
        return _sm.record_action(kind, state="generated", **kw)
    except Exception as exc:
        print("[证据链] 动作记账失败 " + type(exc).__name__, flush=True)
        return ""


@ceylan_runtime.guard(None)
@_serialized_delivery(group=True)
async def send_group_msg(ws, group_id, user_id, text, mention=True, reason="", report=False,
                         reply_profile="", evidence=None):
    from . import group_activity as qq_group_activity
    from . import group_context as qq_group_context
    from . import prompting as qq_prompting

    _gkey = "group-" + str(group_id)
    _pending = _PENDING_DELIVERIES.get(_gkey) or {}
    _prep = reply_delivery.prepare_outbound_text(
        text,
        channel="group",
        reply_profile=reply_profile,
        recent_human=qq_group_context._recent_human_texts(group_id),
        speaker_names=qq_group_context._speaker_names(group_id),
        group_context=qq_group_context.build_group_recent_text(group_id, limit=40)[0],
        dialogue_state=_pending.get("dialogue_state"),
        report=bool(report),
        already_delivered_fn=lambda t: _already_delivered(_gkey, t),
    )
    if not _prep["ok"]:
        if _prep["reason"] in ("echo", "duplicate"):
            print("[发送拦截] group=%s reason=%s -> %r" % (group_id, _prep["reason"], str(text)[:40]), flush=True)
        return False
    text = _prep["text"]
    qq_prompting._food_record(text)
    qq_prompting._tail_record(text)
    if qq_settings.QQ_DRY_RUN:
        print("[DRY-RUN 未发送] group=" + str(group_id) + " -> " + str(text)[:80], flush=True)
        return
    _ev = _action_evidence("group:" + str(group_id), evidence)
    _aid = _record_outbound(
        "group", topic_qq=user_id, visibility="group", scope="group:" + str(group_id),
        text=text, reason=reason or ("回复" if user_id else "主动发言"), evidence=_ev)
    if len(text) > 3500:
        parts = reply_delivery.split_qq_text(text)
        for index, part in enumerate(parts):
            if not await _submit_chat(ws, 'send_group_msg', {
                    'group_id': int(group_id), 'message': [
                        {'type': 'text', 'data': {'text': part}}]}, _aid,
                    evidence=_ev, part=index, parts=len(parts),
                    delivery_payload={'action': 'chat', 'recipient': str(group_id), 'text': text}):
                return False
            qq_group_context.record_bot_group_message(group_id, part, target_uid=user_id)
        return True

    parsed_segments = [{'type': 'text', 'data': {'text': text}}]

    message = []

    if mention and user_id and getattr(ws, "native_text_only", False) is not True:
        message.append({"type": "at", "data": {"qq": str(user_id)}})
        # Add newline before parsed content
        message.append({"type": "text", "data": {"text": "\n"}})
        message.extend(parsed_segments)
    else:
        message.extend(parsed_segments)

    payload = {
        "action": "send_group_msg",
        "params": {
            "group_id": int(group_id),
            "message": message,
            "auto_escape": False,
        },
        "echo": ("act-" + _aid) if _aid else str(uuid.uuid4()),
    }

    if not await _submit_chat(ws, "send_group_msg", payload["params"], _aid, evidence=_ev):
        return False

    # 记一笔：任何路径表态后，其他路径在窗口内不再插话
    try:
        _gid_mark = locals().get("group_id")
        if _gid_mark:
            qq_group_activity._mark_spoke(_gid_mark, qq_group_activity.GROUP_AUTO_REPLY_COOLDOWN)
    except Exception:
        pass

    qq_group_context.record_bot_group_message(group_id, text, target_uid=user_id)
    return True


@_serialized_delivery()
async def send_private_msg(ws, user_id, text, reason="", report=False, reply_profile="",
                           evidence=None, logical_key=None):
    from . import group_context as qq_group_context
    from . import prompting as qq_prompting

    _pkey = "private-user-" + str(user_id)
    _prep = reply_delivery.prepare_outbound_text(
        text,
        channel="private",
        reply_profile=reply_profile,
        recent_human=qq_group_context._recent_human_texts(user_key=_pkey),
        report=bool(report),
        already_delivered_fn=lambda t: _already_delivered(_pkey, t),
    )
    if not _prep["ok"]:
        if _prep["reason"] in ("echo", "duplicate"):
            print("[发送拦截] private=%s reason=%s -> %r" % (user_id, _prep["reason"], str(text)[:40]), flush=True)
        return False
    text = _prep["text"]
    qq_prompting._food_record(text)
    qq_prompting._tail_record(text)
    if qq_settings.QQ_DRY_RUN:
        print("[DRY-RUN 未发送] private user=" + str(user_id) + " -> " + str(text)[:80], flush=True)
        return
    _ev = _action_evidence("private:" + str(user_id), evidence)
    _aid = _record_outbound(
        "dm", target_qq=user_id, topic_qq=user_id, visibility="private",
        scope="private:" + str(user_id), text=text, reason=reason or "回复", evidence=_ev)
    if len(text) > 3500:
        parts = reply_delivery.split_qq_text(text)
        for index, part in enumerate(parts):
            if not await _submit_chat(ws, 'send_private_msg', {
                    'user_id': int(user_id), 'message': [
                        {'type': 'text', 'data': {'text': part}}]}, _aid,
                    logical_key=logical_key,
                    evidence=_ev, part=index, parts=len(parts),
                    delivery_payload={'action': 'chat', 'recipient': str(user_id), 'text': text}):
                return False
            _record_delivered(_pkey, part)
        return True

    parsed_segments = [{'type': 'text', 'data': {'text': text}}]

    payload = {
        "action": "send_private_msg",
        "params": {
            "user_id": int(user_id),
            "message": parsed_segments,
            "auto_escape": False,
        },
        "echo": ("act-" + _aid) if _aid else str(uuid.uuid4()),
    }

    if not await _submit_chat(ws, "send_private_msg", payload["params"], _aid,
                              evidence=_ev, logical_key=logical_key):
        return False

    _record_delivered("private-user-" + str(user_id), text)
    try:
        import proactive_dm
        proactive_dm.mark_contacted(user_id)
    except Exception as exc:
        print('[主动私聊] 联系时间记账失败 ' + type(exc).__name__, flush=True)
    try:
        import affect_engine
        affect_engine.mark_target_contacted(user_id)
    except Exception:
        pass

    # 私聊同群聊：她说出口的好感数字就是真值
    try:
        import affection as _af_pself
        _af_ps = _af_pself.apply_self_any(text, uid=str(user_id),
                                             turn_id=_affection_turn(None, user_id))
        if _af_ps:
            print("[好感·自述] %s -> %s（%s）" % (
                user_id,
                ('%+.1f' % _af_ps['delta']) if _af_ps.get('delta') else '确认',
                _af_ps.get('said') or ''), flush=True)
    except Exception:
        pass
    return True


@ceylan_runtime.guard(None)
async def send_group_image(ws, group_id, image_name, text="", mention=False, user_id=None):
    from . import group_activity as qq_group_activity
    from . import group_context as qq_group_context

    # Validation/fallback must not own the non-reentrant text delivery lock.
    if _consent_blocks(group_id, 'send_group_msg'):
        return False
    safe_name = os.path.basename(image_name.strip())
    host_path = os.path.join(qq_settings.HOST_SHARE_DIR, safe_name)

    if not safe_name:
        await send_group_msg(ws, group_id, user_id, "未指定图片名。", mention=mention)
        return

    if not os.path.exists(host_path):
        await send_group_msg(ws, group_id, user_id, f"未找到图片：{safe_name}", mention=mention)
        return

    message = []

    if mention and user_id:
        message.append({"type": "at", "data": {"qq": str(user_id)}})
        if text:
            message.append({"type": "text", "data": {"text": "\n" + text + "\n"}})
    elif text:
        message.append({"type": "text", "data": {"text": text + "\n"}})

    message.append({
        "type": "image",
        "data": {
            "file": f"{qq_settings.CONTAINER_SHARE_DIR}/{safe_name}"
        }
    })

    payload = {
        "action": "send_group_msg",
        "params": {
            "group_id": int(group_id),
            "message": message,
            "auto_escape": False,
        },
        "echo": str(uuid.uuid4()),
    }

    if qq_settings.QQ_DRY_RUN:
        print('[DRY-RUN 未发图片] ' + safe_name, flush=True)
        return False
    evidence = _action_evidence('group:' + str(group_id))
    aid = _record_outbound('group', topic_qq=user_id, visibility='group',
                           scope='group:' + str(group_id), text='[图片] ' + safe_name,
                           reason='图片', evidence=evidence)
    async with ceylan_runtime.conversation_lock('delivery:group-' + str(group_id)):
        if not await _submit_chat(ws, payload['action'], payload['params'], aid, evidence=evidence):
            return False
        qq_group_context.record_bot_group_message(group_id, f"[图片] {safe_name}")
        qq_group_activity._mark_spoke(group_id, qq_group_activity.GROUP_AUTO_REPLY_COOLDOWN)
    return True


@ceylan_runtime.guard(None)
async def upload_group_file(ws, group_id, file_name, mention=False, user_id=None):
    from . import group_activity as qq_group_activity
    from . import group_context as qq_group_context

    safe_name = os.path.basename(file_name.strip())
    host_path = os.path.join(qq_settings.HOST_SHARE_DIR, safe_name)

    if not safe_name:
        await send_group_msg(ws, group_id, user_id, "未指定文件名。", mention=mention)
        return

    if not os.path.exists(host_path):
        await send_group_msg(ws, group_id, user_id, f"未找到文件：{safe_name}", mention=mention)
        return

    if mention and user_id:
        await send_group_msg(ws, group_id, user_id, f"好啦，我这就把文件传上去：{safe_name}", mention=True)

    payload = {
        "action": "upload_group_file",
        "params": {
            "group_id": int(group_id),
            "file": f"{qq_settings.CONTAINER_SHARE_DIR}/{safe_name}",
            "name": safe_name,
        },
        "echo": str(uuid.uuid4()),
    }

    if not await _submit_media(ws, payload['action'], payload['params'],
                                topic_qq=user_id, label='[文件] ' + safe_name):
        return False
    qq_group_context.record_bot_group_message(group_id, f"[文件] {safe_name}")
    qq_group_activity._mark_spoke(group_id, qq_group_activity.GROUP_AUTO_REPLY_COOLDOWN)
    return True


# ===== 暧昧连发（burst）：把一段暧昧拆成多条短消息按节奏发出去 =====
# 捕获原始发送函数：控制层 install 会替换全局的 send_*，这里留一份未被包装的，
# 这样连发的每一条不会被 reply_chars / bubbles 再切一次。
# 表情包：模型用 [[斗图]] 标记表示这里想甩一张图，发送端据此补发。
STICKER_WISH = {}


def sticker_choice_hint(limit=24, chars=560):
    """她挑表情包时看得见的清单：每张一行「短 id：什么意思（是不是主人校准过的）」。

    `meaning` 这个字段以前只有面板在写、没人在读 —— 她发图走的是 `pick_random()`，
    主人把「这张是无语不是惊讶」改对了，她下一轮照样随机抽、照样猜。
    校准要真的改变行为，就得让她挑的时候读到这张表，并且能点名要哪一张。
    空库或全库没有含义时返回空串：不占提示词，也不让她以为自己有一堆图。
    """
    try:
        import sticker_store
        cat = sticker_store.catalog_for_prompt(limit=limit, chars=chars)
    except Exception as exc:
        print("[表情清单] 生成失败 " + type(exc).__name__, flush=True)
        return ""
    text = str(cat.get("text") or "").strip()
    if not text:
        return ""
    return ("\n\n【她的斗图库：想甩一张时照意思挑，别硬配】\n" + text +
            "\n要哪一张就在回复最后单独写 [[斗图:短id]]（只用上面列出的 id）；"
            "拿不准哪张就只写 [[斗图]]；有贴合气氛的再选。")


def parse_sticker_marker(answer):
    """从回复里摘出斗图标记，返回 (干净文本, 点名的短id 或 '')。

    兼容 `[[斗图]]`、`[[斗图:1a2b3c4d]]` 以及模型偶尔写错的单/全角括号 `[斗图:1a2b3c4d]`、
    `【斗图】`，避免控制标记漏发给 QQ 用户。
    """
    text = str(answer or "")
    want = ""
    pat = r"[\[【]{1,2}\s*斗图\s*(?:[:：]\s*([0-9a-zA-Z_-]{1,16}))?\s*[\]】]{1,2}"
    m = re.search(pat, text)
    if not m:
        return text, want
    want = str(m.group(1) or "").strip()
    text = re.sub(pat, "", text)
    return text.strip(), want
STICKER_COOLDOWN = float(os.getenv("STICKER_COOLDOWN", "45"))
_sticker_last_ts = {}


async def _maybe_send_sticker(ws, group_id=None, user_id=None, want=""):
    """按标记发一张 QQ 收藏表情包；带冷却，避免每次都甩图。

    `want` 是她点名的短 id（`[[斗图:1a2b3c4d]]`）。点名了却找不到（主人刚在面板删掉、
    或她记错了 id）就退回随机抽一张 —— 不能因为一个失效的 id 就整张图发不出去。
    """
    from . import commands as qq_commands
    from . import group_activity as qq_group_activity
    from . import group_context as qq_group_context

    import sticker_store
    action = 'send_group_msg' if group_id else 'send_private_msg'
    recipient = group_id or user_id
    if _consent_blocks(recipient, action):
        return False
    key = ("g:" + str(group_id)) if group_id else ("p:" + str(user_id))
    now = time.time()
    if now - float(_sticker_last_ts.get(key, 0)) < STICKER_COOLDOWN:
        return False
    url = None
    # 一个池子：库里既有群里收来的梗图，也有 qq_face_sync_worker 搬进来的 QQ 收藏。
    # 以前这里在库空时退回「直接发一个 CDN 地址」，等于同时存在两个来源；
    # 现在库空就是空 —— 发不出图会写在日志里，而不是悄悄换成另一套东西。
    try:
        rec = sticker_store.pick_by_sid(want) if want else None
        if want and rec is None:
            print("[表情包] 点名的 %s 不在库里，改随机抽" % str(want)[:12], flush=True)
        if rec is None:
            rec = sticker_store.pick_random()
        if rec:
            # NapCat 在 docker 里，看不见 /opt/qqbot/data/stickers —— 直接发宿主机
            # 路径是静默失败：日志写「已补发一张」，群里什么都没有，used 永远不涨。
            url = qq_commands._napcat_visible(rec.get("abs"))
            _sticker_sent_id = rec.get("id")
        else:
            _sticker_sent_id = None
    except Exception:
        url, _sticker_sent_id = None, None
    if not url:
        return False
    if qq_settings.QQ_DRY_RUN:
        print("[DRY-RUN 未发表情] " + str(url)[:60], flush=True)
        _sticker_last_ts[key] = now
        return True
    try:
        if group_id:
            payload = {"action": "send_group_msg",
                       "params": {"group_id": int(group_id),
                                  "message": [{"type": "image", "data": {"file": url}}]},
                       "echo": str(uuid.uuid4())}
        else:
            payload = {"action": "send_private_msg",
                       "params": {"user_id": int(user_id),
                                  "message": [{"type": "image", "data": {"file": url}}]},
                       "echo": str(uuid.uuid4())}
        scene = ('group:' if group_id else 'private:') + str(recipient)
        evidence = _action_evidence(scene)
        aid = _record_outbound('group' if group_id else 'dm',
                               target_qq='' if group_id else str(user_id), topic_qq=user_id,
                               visibility='group' if group_id else 'private', scope=scene,
                               text='[表情包]', reason='表情包', evidence=evidence)
        async with ceylan_runtime.conversation_lock('delivery:' + key):
            if not await _submit_chat(ws, action, payload['params'], aid, evidence=evidence):
                return False
        _sticker_last_ts[key] = now
        if _sticker_sent_id:
            try:
                sticker_store.bump_used(_sticker_sent_id)   # 面板上「用了几次」才是真的
            except Exception:
                pass
        if group_id:
            qq_group_context.record_bot_group_message(group_id, "[表情包]")
            qq_group_activity._mark_spoke(group_id, qq_group_activity.GROUP_AUTO_REPLY_COOLDOWN)
        print("[表情包] 已补发一张", flush=True)
        return True
    except Exception as e:
        print("[表情包发送失败] " + type(e).__name__ + ": " + str(e)[:80], flush=True)
        return False

_RAW_SEND_PRIVATE = send_private_msg
_RAW_SEND_GROUP = send_group_msg

# ask_openclaw 命中暧昧模式时登记，发送方取用后清除
FLIRT_BURST = {}
def _style_policy():
    """读控制台保存的文风/暧昧策略。改完即时生效，不用重启。"""
    import json as _json
    try:
        path = os.path.join(os.getenv("DATA_DIR", "./data"), "style_policy.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                return _json.load(f) or {}
    except Exception:
        pass
    return {}


FLIRT_BURST_GAP = float(os.getenv("FLIRT_BURST_GAP", "0.9"))
FLIRT_BURST_MAX_LINES = int(os.getenv("FLIRT_BURST_MAX_LINES", "12"))


async def send_flirt_burst_lines(ws, target_key, lines, group_id=None, user_id=None, gap=None):
    """按节奏逐条发出暧昧短句；返回已发送条数。"""
    sent = 0
    total = len(lines)
    for idx, line in enumerate(lines):
        line = (line or "").strip()
        if not line:
            continue
        try:
            if group_id:
                ok = await _RAW_SEND_GROUP(ws, group_id, None, line, mention=False)
            else:
                ok = await _RAW_SEND_PRIVATE(ws, user_id, line)
            if ok is not True:
                print('[连发] 未确认接受，中断且不记已发送', flush=True)
                break
            sent += 1
        except Exception as e:
            print("[暧昧连发中断] " + type(e).__name__ + ": " + str(e)[:80], flush=True)
            break
        # 最后一条前多留一拍，制造"欲言又止"
        if idx < total - 1:
            _gap = float(gap or _style_policy().get("flirt_gap") or FLIRT_BURST_GAP)
            if idx == total - 2:
                _gap *= 1.8
            await asyncio.sleep(_gap)
    return sent
