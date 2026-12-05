"""QQ group message handling and direct group replies."""

import asyncio
import ceylan_runtime
import conversation_state
import re
import reply_delivery
import reply_policy
import time
from onebot_message import extract_tool_attachments
from onebot_message import group_address
from onebot_message import parse_message
from onebot_transport import message_segments
from project_config import BOT_ALL_NAMES
from reply_subject import image_reference_intent
from reply_text import _is_silence
from reply_text import scrub_silence
from . import commands as qq_commands
from . import delivery as qq_delivery
from . import generation as qq_generation
from . import group_activity as qq_group_activity
from . import group_context as qq_group_context
from . import history as qq_history
from . import prompting as qq_prompting
from . import recovery as qq_recovery
from . import settings as qq_settings
from . import transport as qq_transport
from . import vision as qq_vision
from . import voice as qq_voice


async def handle_group_message(ws, event):
    self_id = str(event.get("self_id", ""))
    user_id = str(event.get("user_id", ""))
    # 说话人昵称：传话筒（_maybe_handle_relay）要用。原来只在
    # _direct_group_reply_locked / _handle_private_message 里取，这里漏了，
    # 群聊每轮都在 _maybe_handle_relay 抛 NameError 并被 except 吞掉，
    # 等于传话筒在群聊路径上从未生效。
    _sender = event.get("sender") or {}
    _speaker_nick = (
        (_sender.get("card") or _sender.get("nickname") or "")
        if isinstance(_sender, dict) else ""
    )

    if user_id == self_id:
        return

    if qq_transport.is_ignored_sender(event):
        sender = event.get("sender") or {}
        nickname = sender.get("nickname", "") if isinstance(sender, dict) else ""
        card = sender.get("card", "") if isinstance(sender, dict) else ""
        print(f"[忽略群管家] user={user_id} nickname={nickname} card={card}", flush=True)
        return

    group_id = str(event.get("group_id", ""))

    if group_id in qq_settings.BLOCKED_GROUP_IDS:
        return

    # 传话筒（_maybe_handle_relay）要用它取近期历史；与
    # _direct_group_reply_locked 的键格式保持一致。
    user_key = f"group-{group_id}"

    segments = message_segments(event)
    at_me, text, image_urls, voice_recs = parse_message(event, segments=segments)

    # 有人在解释/纠正表情包的意思：先学下来，再正常聊天
    if image_urls and text:
        try:
            if await qq_vision._learn_sticker_meaning(ws, text, image_urls, group_id, user_id):
                pass        # 学完继续按普通消息回，不打断对话
        except Exception as _lme:
            print("[表情] 学习含义失败 " + type(_lme).__name__, flush=True)

    # 语音条先转成文字：有内容才接，无意义就完全不理会
    if voice_recs:
        try:
            _vt = await qq_voice.transcribe_voice_segments(voice_recs, session='group:' + str(group_id), visibility='group')
        except Exception as _vte:
            print("[语音转写] 群聊失败 " + type(_vte).__name__, flush=True)
            _vt = ""
        if not _vt or qq_voice._meaningless_text(_vt):
            print("[语音转写] 没听出内容，这轮不理 raw=%r" % (str(_vt)[:30],), flush=True)
            return
        text = _vt + qq_voice.region_join(_vt, text)
    if not text and not image_urls:
        print(f"[群忽略] 空非文本消息 group={group_id} user={user_id}", flush=True)
        return
    _is_non_chat_card = bool(qq_group_context._NON_CHAT_ONLY.match(re.sub(r"\s+", "", text)) and not image_urls)

    # 先记录所有群消息，供每3小时巡群使用
    qq_delivery._TURN_VERSIONS["group-"+group_id] = qq_delivery._TURN_VERSIONS.get("group-"+group_id, 0) + 1
    address = group_address(event, segments, qq_history.group_message_cache[group_id])
    qq_group_context.record_group_message(event, text, image_urls=image_urls, address=address)
    import trigger_ledger
    source_id = qq_history.group_message_cache[group_id][-1].get("event_id") if qq_history.group_message_cache[group_id] else None
    trigger_ledger.capture("group:" + group_id, [source_id] if source_id else [])
    if _is_non_chat_card and not at_me:
        print(f"[群忽略] 转发/卡片消息无正文不自动搭话 group={group_id} text={text}", flush=True)
        return

    # 本次消息自身 id（用于“引用回复”“收藏”“撤回”定位）
    this_msg_id = event.get("message_id")
    quoted_id = address.quote_id
    import conversation_plan as cp
    row = {"user_id": user_id, "text": text, "image_urls": image_urls,
           "at_targets": address.at_targets, "reply_to_user": address.reply_user}
    aliases = qq_group_activity._group_aliases(group_id)
    aliases.update({str(name): self_id for name in BOT_ALL_NAMES if name})
    direction = cp.direction_of(row, self_id, aliases)
    if direction == 'other_recipient' and not at_me:
        print('[会话归属] 消息指向其他人，不分发工具或抢答', flush=True)
        return
    directed = at_me or direction == 'directed'
    if voice_recs and directed and qq_voice._should_reply_by_voice():
        try:
            await qq_voice._voice_and_send(ws, text, group_id, user_id, False, at_me)
            return
        except Exception as exc:
            print('[语音回复] 失败 ' + type(exc).__name__, flush=True)

    # —— 管理型聊天指令：@机器人或触发词 + /命令 ——
    handled_cmd = await qq_commands.handle_admin_commands(
        ws, event, group_id, user_id, text,
        at_me=at_me, this_msg_id=this_msg_id, quoted_id=quoted_id
    )
    if handled_cmd:
        return

    # 斗图表情包指令（收藏/发送/列表/删除）
    try:
        handled_sticker = await qq_commands.handle_sticker_command(
            ws, event, group_id, user_id, text,
            at_me=at_me, this_msg_id=this_msg_id, quoted_id=quoted_id,
            image_urls=image_urls, is_private=False
        )
        if handled_sticker:
            return
    except Exception as e:
        print(f"[斗图指令处理失败] {e}", flush=True)

    # ── 好感度：这一句是在对她好还是得罪她 ──
    # 只在直接对她说话或刚接过她话茬且未点名他人时计分，避免群友互相吐槽被误扣成骂机器人。
    try:
        import affection as _af
        _af.set_nick(user_id, qq_delivery._af_nick_of(group_id, user_id))
        _other_named = any(
            len(str(name)) >= 2 and str(name) in str(text)
            for name, target in (aliases or {}).items()
            if str(target) not in (self_id, str(user_id))
        )
        _recent_bot = any(
            m.get("is_bot") and (time.time() - float(m.get("ts") or 0)) <= 90
            for m in list(qq_history.group_message_cache.get(group_id, ()))[-6:]
        )
        if directed or (_recent_bot and not _other_named):
            _af_d, _af_note = _af.judge_and_bump(user_id, text, turn_id=qq_delivery._affection_turn(group_id, user_id))
            if _af_d:
                print("[好感] %s %s%.1f（%s）"
                      % (user_id, "涨" if _af_d > 0 else "跌", _af_d, _af_note), flush=True)
            if directed and _af_d >= 0:
                _af_w = _af.record_interaction(user_id, directed=True)
                if _af_w:
                    print("[好感] %s 涨%.1f（常来聊天）" % (user_id, _af_w), flush=True)
    except Exception as _afe:
        print("[好感] 判定失败 " + type(_afe).__name__, flush=True)
    # ── 统一意图识别：只用于记日志和校验，实际分发仍走各 handle_* ──
    # 误判很难复现，所以每句都留一行判定结果，之后翻日志就能查到是哪一步抢走的。
    try:
        import tool_intent as _ti
        _ti_drawing = False
        try:
            import draw_flow as _df2
            _ti_drawing = bool(_df2.has_pending(group_id))
        except Exception:
            pass
        _ti_pl = _ti.detect(text, drawing=_ti_drawing)
        print("[工具判定] " + str(text)[:24] + " | " + _ti.summary(_ti_pl), flush=True)
    except Exception:
        pass

    # ── 工具分发 · 顺序即优先级 ──
    # ① 叫停：正在画图时用户说"别画了"，必须最先接住，否则会被别的判定吞掉
    try:
        if await qq_commands._maybe_cancel_draw(ws, text, group_id, user_id, is_private=False, at_me=at_me):
            return
    except Exception as e:
        print("[绘图叫停异常] " + type(e).__name__ + ": " + str(e)[:100], flush=True)

    # ② 绘图：开销最大、判定最明确（有"画/生成图"这类动词），排在唱歌前面
    #    —— 「唱歌的时候画张画」这种句子应该去画画，不该被点歌抢走
    try:
        if await qq_commands.handle_draw_command(ws, text, group_id, user_id, is_private=False, at_me=at_me):
            return
    except Exception as e:
        print("[绘图指令异常] " + type(e).__name__ + ": " + str(e)[:100], flush=True)

    # ③ 点歌：要她唱（群聊需 @ / 主人 / 管理员）
    try:
        if await qq_voice.handle_sing_command(ws, text, group_id, user_id, is_private=False, at_me=at_me):
            return
    except Exception as e:
        print("[点歌指令异常] " + type(e).__name__ + ": " + str(e)[:100], flush=True)

    # ④ 语音：要她用嘴"说"的（最轻，放最后）
    try:
        if await qq_voice.handle_voice_command(ws, text, group_id, user_id, is_private=False, at_me=at_me):
            return
    except Exception as e:
        print("[语音指令异常] " + type(e).__name__ + ": " + str(e)[:100], flush=True)

    if not directed:
        qq_group_activity.schedule_auto_reply(ws, group_id, user_id, text)
        return

    try:
        if await qq_group_activity._maybe_handle_relay(ws, text, user_id, _speaker_nick, group_id, user_key, at_me=at_me, self_id=self_id):
            return
    except Exception as e:
        print("[传话筒异常] " + type(e).__name__ + ": " + str(e)[:100], flush=True)

    asset_type, asset_name = qq_commands.parse_send_asset_command(text)

    if asset_type == "image":
        print(f"[发图命令] group={group_id} user={user_id} file={asset_name}", flush=True)
        await qq_delivery.send_group_image(
            ws,
            group_id,
            asset_name,
            text="图来。",
            mention=at_me,
            user_id=user_id,
        )
        return

    if asset_type == "file":
        print(f"[发文件命令] group={group_id} user={user_id} file={asset_name}", flush=True)
        await qq_delivery.upload_group_file(
            ws,
            group_id,
            asset_name,
            mention=at_me,
            user_id=user_id,
        )
        return

    task_text = qq_commands.extract_task_text(text)

    if task_text:
        if user_id not in qq_settings.ADMIN_QQ_IDS:
            await qq_delivery.send_group_msg(ws, group_id, user_id, "此乃任务模式，非执令之人不可启也。", mention=at_me)
            return

        print(f"[收到任务] group={group_id} user={user_id} task={task_text}", flush=True)
        ceylan_runtime.spawn_task(qq_commands.run_agent_task(ws, group_id, user_id, task_text, mention=at_me))
        return

    await _direct_group_reply(ws, event, group_id, user_id, text, image_urls,
                              at_me, this_msg_id, quoted_id)


async def _direct_group_reply(ws, event, group_id, user_id, text, image_urls,
                              at_me, this_msg_id, quoted_id):
    async with ceylan_runtime.conversation_lock("group-turn:"+str(group_id)):
        try:
            await _direct_group_reply_locked(ws, event, group_id, user_id, text,
                                             image_urls, at_me, this_msg_id, quoted_id)
        finally:
            qq_group_activity._finish_speak(group_id, False)


async def _direct_group_reply_locked(ws, event, group_id, user_id, text, image_urls,
                                    at_me, this_msg_id, quoted_id):
    # 群聊统一用群级 key：@、自动接话、巡群共用同一份对话历史
    user_key = f"group-{group_id}"
    trigger_row = next((m for m in reversed(qq_history.group_message_cache[group_id])
                        if this_msg_id is not None and str(m.get("message_id")) == str(this_msg_id)), {})
    trigger_seq = int(trigger_row.get("seq") or qq_history.group_message_seq[group_id])
    import trigger_ledger
    scope = "group:" + str(group_id)
    trigger_id = trigger_row.get("event_id")
    input_event_ids = [trigger_id] if trigger_id else trigger_ledger.captured(scope)
    trigger_ledger.capture(scope, input_event_ids)
    trigger = "@" if at_me else "关键词"

    print(f"[收到{trigger}] group={group_id} user={user_id} text={text}", flush=True)

    _sender = event.get("sender") or {}
    _speaker_nick = (
        (_sender.get("card") or _sender.get("nickname") or "")
        if isinstance(_sender, dict) else ""
    )

    import reply_latency
    qq_group_activity._claim_speak(group_id)
    try:
        if not image_urls and image_reference_intent(text):
            image_urls = qq_vision.get_recent_group_image_urls(
                group_id,
                user_id=user_id,
                max_images=qq_settings.MAX_CONTEXT_IMAGES,
                max_age_seconds=qq_settings.RECENT_IMAGE_MAX_AGE_SECONDS
            )

            # QQ/NapCat 有时会先上报文字、后上报图片；没找到图就稍等再找一次
            timing = reply_latency.current()
            elapsed = time.monotonic() - timing.arrival if timing is not None else 0
            image_wait = min(qq_settings.IMAGE_WAIT_AFTER_TEXT_SECONDS, max(0, 0.85 - elapsed))
            if not image_urls and image_wait > 0:
                print(
                    f"[群聊等图] group={group_id} user={user_id} text={text} wait={image_wait:.2f}s",
                    flush=True
                )
                await asyncio.sleep(image_wait)

                image_urls = qq_vision.get_recent_group_image_urls(
                    group_id,
                    user_id=user_id,
                    max_images=qq_settings.MAX_CONTEXT_IMAGES,
                    max_age_seconds=qq_settings.RECENT_IMAGE_MAX_AGE_SECONDS
                )

            if image_urls:
                print(
                    f"[群聊补图] group={group_id} user={user_id} text={text} images={len(image_urls)}",
                    flush=True
                )
            else:
                print(
                    f"[群聊无图可补] group={group_id} user={user_id} text={text}",
                    flush=True
                )

        # 窗口内的引用由实录保留，只有窗口之外的显式引用才单独补。
        _ctx = ""
        try:
            cache = list(qq_history.group_message_cache[group_id])
            anchor_index = next((i for i in range(len(cache) - 1, -1, -1)
                                 if cache[i].get("seq") == trigger_seq), len(cache) - 1)
            window = cache[max(0, anchor_index - conversation_state.GROUP_WINDOW_SIZE + 1):anchor_index]
            if quoted_id is not None and not any(str(row.get("message_id")) == str(quoted_id) for row in window):
                _qt = await qq_group_context._quoted_text(quoted_id, group_id=group_id)
                if _qt:
                    _ctx = "当前群友明确引用的原文：「%s」" % _qt[:120]
                    print("[引用上下文] " + _qt[:60], flush=True)
        except Exception:
            pass

        token = qq_delivery._TURN_CONTEXT.set({"mentioned": True, "speaker_id": user_id,
                                  "seq": trigger_seq, "input_event_ids": input_event_ids,
                                  "attachments": extract_tool_attachments(event)})
        try:
            answer = await qq_generation.ask_openclaw(
                user_key, text, group_id=group_id, image_urls=image_urls,
                context_note=_ctx, speaker_id=user_id, speaker_nick=_speaker_nick)
        finally:
            qq_delivery._TURN_CONTEXT.reset(token)
        qq_history.mark_group_periodic_done(group_id, max(trigger_seq, qq_history.group_last_periodic_seq.get(group_id, 0)))
    except Exception as e:
        import traceback as _tb
        print("[模型请求失败] " + type(e).__name__ + ": " + str(e)[:300], flush=True)
        _tb.print_exc()
        answer = reply_policy.recover("network_error")

    if qq_recovery._schedule_qq_recovery(ws, user_key, user_id, this_msg_id, input_event_ids,
                             group_id=group_id, sequence=trigger_seq):
        return

    # 她这轮决定闭嘴：一个字都别发出去
    if _is_silence(answer):
        print("[回复] 本轮选择沉默，未发送", flush=True)
        qq_group_activity._finish_speak(group_id, False)
        return
    answer = scrub_silence(answer or "")
    if not answer.strip():
        print("[回复] 清洗后为空，未发送", flush=True)
        return
    answer = reply_policy.personalize_fallback(answer, scope="group:" + str(group_id))
    _gt = reply_latency.current()
    if _gt is not None:
        _gt.expected = answer.strip()

    print(f"[回复] {answer}", flush=True)

    # Optional media starts only after text acceptance, outside the turn's critical path.
    _wish = qq_delivery.STICKER_WISH.pop(user_key, False)
    _sticker_want = str(_wish) if _wish is not True else ""

    # 暧昧模式（群聊）：按登记的行逐条发出
    _burst = qq_delivery.FLIRT_BURST.pop(user_key, None)
    if _burst and (time.time() - float(_burst.get("ts", 0))) < 180:
        _n = await qq_delivery.send_flirt_burst_lines(ws, None, _burst.get("lines") or [], group_id=group_id)
        qq_group_activity._mark_spoke(group_id, qq_group_activity.GROUP_AUTO_REPLY_COOLDOWN)
        print(f"[群聊连发] 已发送 {_n} 条", flush=True)
        qq_group_activity._finish_speak(group_id, _n > 0)
        if _wish and _n > 0:
            qq_transport._spawn(qq_delivery._maybe_send_sticker(ws, group_id, None, want=_sticker_want))
        return

    # 引用回复：若开启且能定位到被触发消息，则用 reply 段引用它
    quote_target = None
    if qq_transport.AUTO_QUOTE_REPLY:
        quote_target = this_msg_id
    if quote_target is not None:
        delivery_started = False
        try:
            _q_profile = str((qq_delivery._PENDING_DELIVERIES.get(user_key) or {}).get("reply_profile") or "chat")
            _q_prep = reply_delivery.prepare_outbound_text(
                answer,
                channel="group_quote",
                reply_profile=_q_profile,
                speaker_names=qq_group_context._speaker_names(group_id),
                group_context=qq_group_context.build_group_recent_text(group_id, limit=40)[0],
                dialogue_state=(qq_delivery._PENDING_DELIVERIES.get(user_key) or {}).get("dialogue_state"),
                already_delivered_fn=lambda t: qq_delivery._already_delivered(user_key, t),
                is_question=qq_prompting._is_question(text),
            )
            if not _q_prep["ok"]:
                if _q_prep["reason"] == "duplicate":
                    print("[回复去重] 引用回复重复，未发送", flush=True)
                qq_group_activity._finish_speak(group_id, False)
                return
            answer = _q_prep["text"]
            async with ceylan_runtime.conversation_lock("delivery:"+user_key):
                if qq_delivery._already_delivered(user_key, answer):
                    return
                parts = [{"type":"reply","data":{"id":str(quote_target)}}]
                if at_me:
                    parts.extend([{"type":"at","data":{"qq":str(user_id)}},
                                  {"type":"text","data":{"text":"\n"}}])
                parts.append({'type': 'text', 'data': {'text': answer}})
                evidence = qq_delivery._action_evidence(scope)
                action_id = qq_delivery._record_outbound("group", target_qq=user_id, topic_qq=user_id,
                                             visibility="group", scope=scope, text=answer,
                                             reason="引用回复", evidence=evidence) if not qq_settings.QQ_DRY_RUN else ""
                delivery_started = True
                if not await qq_delivery._submit_chat(ws, "send_group_msg",
                                          {"group_id": int(group_id), "message": parts},
                                          action_id, evidence=evidence):
                    return
                qq_group_context.record_bot_group_message(group_id, answer, target_uid=user_id)
            qq_group_activity._finish_speak(group_id, True)
            if _wish:
                qq_transport._spawn(qq_delivery._maybe_send_sticker(ws, group_id, None, want=_sticker_want))
            return
        except Exception as e:
            if delivery_started:
                print("[引用回复] 投递或记账异常，停止重试 " + type(e).__name__, flush=True)
                return
            print("[引用回复失败，回退普通回复] " + type(e).__name__, flush=True)

    profile = str((qq_delivery._PENDING_DELIVERIES.get(user_key) or {}).get('reply_profile') or 'chat')
    accepted = await qq_delivery.send_group_msg(ws, group_id, user_id, answer, mention=at_me, reply_profile=profile)
    qq_group_activity._finish_speak(group_id, accepted is True)
    if _wish and accepted is True:
        qq_transport._spawn(qq_delivery._maybe_send_sticker(ws, group_id, None, want=_sticker_want))
