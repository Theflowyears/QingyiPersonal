"""QQ private message handling and observation."""

import private_inbox
import re
import reply_policy
import time
from onebot_message import extract_quoted_message_id
from onebot_message import extract_tool_attachments
from onebot_message import parse_message
from reply_subject import image_reference_intent
from reply_text import _is_silence
from reply_text import scrub_silence
from . import commands as qq_commands
from . import delivery as qq_delivery
from . import generation as qq_generation
from . import group_activity as qq_group_activity
from . import group_context as qq_group_context
from . import prompting as qq_prompting
from . import recovery as qq_recovery
from . import settings as qq_settings
from . import transport as qq_transport
from . import vision as qq_vision
from . import voice as qq_voice


_PRIVATE_INBOX = {}


def _record_private_observation(event):
    uid = str(event.get('user_id') or '')
    if not uid or uid == str(event.get('self_id') or ''):
        return
    try:
        import self_model
        import proactive_dm
        proactive_dm.mark_contacted(uid)
        _at, text, images, voice = parse_message(event)
        if not text:
            text = '[语音]' if voice else '[图片]' if images else str(event.get('raw_message') or '')
        mid = event.get('message_id') or self_model._sha(str(text)[:60])
        _evidence = qq_group_context._message_evidence(event, text, images, private=True)
        _eid = self_model.record_event(
            "private_message", ts=event.get('time') or time.time(),
            session='private:' + uid, actor_qq=uid, visibility='private',
            payload=_evidence, dedupe="p:%s:%s" % (uid, mid))
        self_model.ingest_explicit_belief(_eid)
        qq_group_context._note_valence_candidate(_eid, "private_message", 'private:' + uid, text,
                                _evidence, at=event.get('time') or time.time())
        try:
            import affect_engine as _ae_pm
            _sender_pm = event.get('sender') or {}
            _nick_pm = (_sender_pm.get('card') or _sender_pm.get('nickname') or '') if isinstance(_sender_pm, dict) else ''
            _ae_pm.on_message(
                text,
                session='private:' + uid,
                speaker_id=uid,
                speaker_nick=str(_nick_pm),
                addressed_to_self=True,
                is_master=(uid in qq_settings.MASTER_QQ_IDS),
                event_id=str(_eid or ""),
                now=event.get('time'),
            )
            _ae_pm.mark_target_contacted(uid, now=event.get('time'))
        except Exception:
            pass
        import trigger_ledger
        trigger_ledger.note('private:' + uid, _eid, ts=event.get('time') or time.time())
        return _eid
    except Exception as exc:
        print('[认知] 私聊入站记账失败 ' + type(exc).__name__, flush=True)


async def handle_private_message(ws, event):
    uid = str(event.get("user_id") or "")
    if not uid or uid == str(event.get("self_id") or ""):
        return
    event = {**event, "_input_event_id": _record_private_observation(event)}
    key = "private-user-"+uid
    qq_delivery._TURN_VERSIONS[key] = qq_delivery._TURN_VERSIONS.get(key, 0) + 1
    await private_inbox.enqueue(_PRIVATE_INBOX, uid, ws, event, _handle_private_message)


async def _handle_private_message(ws, event):
    import trigger_ledger

    user_id = str(event.get("user_id", ""))
    user_key = f"private-user-{user_id}"
    version = qq_delivery._TURN_VERSIONS.get(user_key, 0)
    input_event_ids = event.get("_input_event_ids")
    if not event.get('_observations_recorded'):
        event_id = _record_private_observation(event)
        input_event_ids = [event_id] if event_id else []
    trigger_ledger.capture("private:" + user_id, input_event_ids)
    self_id = str(event.get("self_id", ""))
    _sender = event.get("sender") or {}
    _speaker_nick = (
        (_sender.get("card") or _sender.get("nickname") or "")
        if isinstance(_sender, dict) else ""
    )

    if user_id == self_id:
        return

    _at_me, text, image_urls, voice_recs = parse_message(event)

    if image_urls and text:
        try:
            await qq_vision._learn_sticker_meaning(ws, text, image_urls, None, user_id)
        except Exception as _lme2:
            print("[表情] 私聊学习含义失败 " + type(_lme2).__name__, flush=True)

    if voice_recs:
        try:
            _vt2 = await qq_voice.transcribe_voice_segments(voice_recs, session='private:' + str(user_id), visibility='private')
        except Exception as _vte2:
            print("[语音转写] 私聊失败 " + type(_vte2).__name__, flush=True)
            _vt2 = ""
        if not _vt2 or qq_voice._meaningless_text(_vt2):
            print("[语音转写] 没听出内容，不回应 raw=%r" % (str(_vt2)[:30],), flush=True)
            return
        text = _vt2 + qq_voice.region_join(_vt2, text)
        if qq_voice._should_reply_by_voice():
            try:
                await qq_voice._voice_and_send(ws, _vt2, None, user_id, True, False)
                return
            except Exception as _ve3:
                print("[语音回复] 私聊失败 " + type(_ve3).__name__, flush=True)

    if not text:
        text = event.get("raw_message", "").strip()

    if not text and not image_urls:
        print(f"[私聊忽略] 空非文本消息 user={user_id}", flush=True)
        return
    if qq_group_context._NON_CHAT_ONLY.match(re.sub(r"\s+", "", text)) and not image_urls:
        print(f"[私聊忽略] 转发/卡片消息未展开 user={user_id} text={text}", flush=True)
        return

    # /power —— 私聊直接问体检报告
    if re.search(r"/power|/体检|/状态|/性能", str(text).lower()):
        if str(user_id) not in qq_settings.MASTER_QQ_IDS:
            return
        _ptxt = ""
        try:
            import power_stat
            _ptxt = power_stat.report()
        except Exception as _ppe:
            print("[体检] 失败 " + type(_ppe).__name__, flush=True)
            _ptxt = "我这会儿有点晕，体检报告拿不出来。"
        await qq_delivery.send_private_msg(ws, user_id, _ptxt)
        return

    # 当前私聊消息带图：先缓存图片，并且一进来就安排看图（不等回复完）
    if image_urls:
        qq_vision.remember_private_images(user_id, image_urls)
        # 会话键必须和 ask_openclaw 用的 user_key 一致，否则笔记写了也查不到，
        # 私聊第一张表情就永远只能带着原图去回 —— 她就开始解说画面。
        qq_vision._note_at_ingest(image_urls, "private-user-" + str(user_id), sensitive=True)

    # 当前消息没图，但用户在问“看图/这图/上图”：自动取最近私聊图片
    if not image_urls and image_reference_intent(text):
        image_urls = qq_vision.get_recent_private_image_urls(
            user_id,
            max_images=qq_settings.MAX_CONTEXT_IMAGES
        )

        if image_urls:
            print(
                f"[私聊补图] user={user_id} text={text} images={len(image_urls)}",
                flush=True
            )

    # 私聊也支持斗图表情包指令 + 引用上下文
    this_msg_id = event.get("message_id")
    quoted_id = extract_quoted_message_id(event)
    try:
        handled_sticker = await qq_commands.handle_sticker_command(
            ws, event, None, user_id, text,
            at_me=False, this_msg_id=this_msg_id, quoted_id=quoted_id,
            image_urls=image_urls, is_private=True
        )
        if handled_sticker:
            return
    except Exception as e:
        print(f"[私聊斗图指令失败] {e}", flush=True)

    # ── 好感度（同群聊）──
    try:
        import affection as _af2
        _af2.set_nick(user_id, locals().get("_speaker_nick") or "")
        _af2_d, _af2_note = _af2.judge_and_bump(user_id, text, turn_id=qq_delivery._affection_turn(None, user_id))
        if _af2_d:
            print("[好感] %s %s%.1f（%s）"
                  % (user_id, "涨" if _af2_d > 0 else "跌", _af2_d, _af2_note), flush=True)
        if _af2_d >= 0:
            _af2_w = _af2.record_interaction(user_id, directed=True)
            if _af2_w:
                print("[好感] %s 涨%.1f（常来聊天）" % (user_id, _af2_w), flush=True)

    except Exception:
        pass
    # ── 统一意图识别（同群聊）──
    try:
        import tool_intent as _ti2
        _ti2_pl = _ti2.detect(text, drawing=False)
        print("[工具判定] " + str(text)[:24] + " | " + _ti2.summary(_ti2_pl), flush=True)
    except Exception:
        pass

    # ── 工具分发 · 顺序即优先级（和群聊保持一致）──
    # ① 叫停
    try:
        if await qq_commands._maybe_cancel_draw(ws, text, None, user_id, is_private=True, at_me=False):
            return
    except Exception as e:
        print("[私聊叫停异常] " + type(e).__name__ + ": " + str(e)[:100], flush=True)

    # ② 绘图
    try:
        if await qq_commands.handle_draw_command(ws, text, None, user_id, is_private=True, at_me=False):
            return
    except Exception as e:
        print("[私聊绘图异常] " + type(e).__name__ + ": " + str(e)[:100], flush=True)

    # ③ 点歌
    try:
        if await qq_voice.handle_sing_command(ws, text, None, user_id, is_private=True, at_me=False):
            return
    except Exception as e:
        print("[私聊点歌异常] " + type(e).__name__ + ": " + str(e)[:100], flush=True)

    # ④ 语音
    try:
        if await qq_voice.handle_voice_command(ws, text, None, user_id, is_private=True, at_me=False):
            return
    except Exception as e:
        print("[私聊语音异常] " + type(e).__name__ + ": " + str(e)[:100], flush=True)

    try:
        if await qq_group_activity._maybe_handle_relay(ws, text, user_id, _speaker_nick, None, user_key,
                                     self_id=str(event.get("self_id") or "")):
            return
    except Exception as e:
        print("[私聊传话筒异常] " + type(e).__name__ + ": " + str(e)[:100], flush=True)

    print(f"[收到私聊] user={user_id} text={text} images={len(image_urls)}", flush=True)

    unanswered = event.get("_unanswered_text") or ""
    if re.fullmatch(r"(?:算了|先不问了|不用查了|别查了|不用回答了|不用回了)[。！!，,~～]*",
                    text.strip()):
        unanswered = ""
    # The latest message alone drives explicit commands above. An unfinished
    # question and its follow-up are one user turn for the conversation model.
    model_text = unanswered + "\n" + text if unanswered else text
    turn_token = qq_delivery._TURN_CONTEXT.set({"input_event_ids": input_event_ids, "version": version})
    try:
        answer = await qq_generation.ask_openclaw(
            user_key, model_text, image_urls=image_urls, speaker_id=user_id,
            speaker_nick=_speaker_nick,
            speaker_sex=str(_sender.get("sex") or "") if isinstance(_sender, dict) else "",
            attachments=extract_tool_attachments(event))
    except Exception as e:
        import traceback as _tb
        print("[模型请求失败] " + type(e).__name__ + ": " + str(e)[:300], flush=True)
        _tb.print_exc()
        answer = reply_policy.recover("network_error")
    finally:
        qq_delivery._TURN_CONTEXT.reset(turn_token)

    if version != qq_delivery._TURN_VERSIONS.get(user_key, 0):
        qq_delivery._PENDING_DELIVERIES.pop(user_key, None)
        qq_delivery.STICKER_WISH.pop(user_key, None)
        qq_delivery.FLIRT_BURST.pop(user_key, None)
        print("[私聊队列] 对方补充了新内容，丢弃旧回复", flush=True)
        return model_text[:1200] if unanswered or qq_prompting._is_question(text) else None
    if qq_recovery._schedule_qq_recovery(ws, user_key, user_id, event.get("message_id"), input_event_ids or [],
                             version=version):
        return
    if _is_silence(answer):
        print("[私聊回复] 本轮选择沉默，未发送", flush=True)
        return
    answer = scrub_silence(answer or "").strip() or reply_policy.recover("empty_private")
    answer = reply_policy.personalize_fallback(answer, scope="private:" + str(user_id))
    import reply_latency as _rl_p
    _pt = _rl_p.current()
    if _pt is not None:
        _pt.expected = answer.strip()

    print(f"[私聊回复] {answer}", flush=True)

    # Optional media must not hold up the first bubble or the private inbox.
    _wish = qq_delivery.STICKER_WISH.pop(user_key, False)
    _sticker_want = str(_wish) if _wish is not True else ""

    # 暧昧模式：按登记的行逐条发出，制造连珠节奏
    _burst = qq_delivery.FLIRT_BURST.pop(user_key, None)
    if _burst and (time.time() - float(_burst.get("ts", 0))) < 180:
        _n = await qq_delivery.send_flirt_burst_lines(ws, None, _burst.get("lines") or [],
                                          user_id=user_id, gap=_burst.get("gap"))
        print(f"[私聊连发] 已发送 {_n} 条", flush=True)
        if _wish and _n > 0:
            qq_transport._spawn(qq_delivery._maybe_send_sticker(ws, None, user_id, want=_sticker_want))
        return

    profile = str((qq_delivery._PENDING_DELIVERIES.get(user_key) or {}).get('reply_profile') or 'chat')
    accepted = await qq_delivery.send_private_msg(ws, user_id, answer, reply_profile=profile)
    if _wish and accepted is True:
        qq_transport._spawn(qq_delivery._maybe_send_sticker(ws, None, user_id, want=_sticker_want))
