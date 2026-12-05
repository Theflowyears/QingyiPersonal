"""Shared reply generation, tool dispatch and reply policy."""

import asyncio
import ceylan_runtime
import conversation_state
import hashlib
import model_calls
import os
import prompt_context_builder
import re
import reply_policy
import reply_postprocess
import time
from outgoing_sanitize import echoes_prompt
from project_config import BOT_SELF_NAME
from prompt_snapshot import remember_prompt_snapshot
from reply_prompt import compose_turn_context
from reply_prompt import prepare_system_messages
from reply_subject import _art_subject_hint
from reply_subject import _attribution_hint
from reply_subject import _fix_self_other_inversion
from reply_subject import _refers_to_image
from reply_subject import image_reference_intent
from reply_text import _drop_stale_affection
from reply_text import _is_silence
from . import delivery as qq_delivery
from . import group_activity as qq_group_activity
from . import group_context as qq_group_context
from . import history as qq_history
from . import lookup as qq_lookup
from . import memory_workers as qq_memory_workers
from . import prompting as qq_prompting
from . import settings as qq_settings
from . import tool_requests as qq_tool_requests
from . import transport as qq_transport
from . import video as qq_video
from . import vision as qq_vision


def make_periodic_reply_fingerprint(text):
    t = (text or "").strip().lower()
    t = re.sub(r"\s+", "", t)
    t = re.sub(r"[，。！？、,.!?;；:：\[\]【】()（）\"'“”‘’`~]", "", t)

    if not t:
        return ""

    return hashlib.sha1(t.encode("utf-8")).hexdigest()


def is_bad_periodic_answer(text):
    t = (text or "").strip()

    if not t:
        return True

    upper = t.upper()

    # 巡群模式下，只要模型输出 SILENCE，无论前后夹了什么废话，都不发群
    if _is_silence(t):
        return True

    bad_phrases = [
        "No response from OpenClaw",
        "no response from openclaw",
        "No response",
        # 旧版兜底句是文言腔，和角色「现代人语域」的设定不符，已经从
        # 发话里换掉；这里继续拦着，是为了历史聊天记录和已入库的副本
        # 不会被当成她说的话重复使用。
        "吾一时失语",
        "未得佳答",
        # 新兜底句同样属于「模型挂了」的标记，不是她的想法。
        # 不列进来的话，后台那几条自主链路（补一条 / 主动分享 / 记想法）
        # 就会在一次模型故障时把这句卡壳话当真心话发出去或永久存进档案。
        "我脑子突然卡壳",
        "null",
        "None",
        "undefined",
        "BOOTSTRAP.md",
        "IDENTITY.md",
        "USER.md",
        "SOUL.md",
        "Bootstrap cannot be completed",
        "workspace",
        "OpenClaw",
        "初始化",
        "birth certificate",
        "blank templates",
    ]

    if reply_policy.is_degraded_reply(t):
        return True

    for phrase in bad_phrases:
        if phrase.lower() in t.lower():
            return True

    return False


def _lane_answer_usable(text, max_chars=600):
    """后台补发那条链路的门槛：这句话到底能不能发出去 / 能不能当成她的想法存下来。

    这里必须比 `_is_silence` 多挡一层：模型调用失败时 `call_openclaw` 回的是
    兜底句「唔…我脑子突然卡壳了，你再说一遍嘛」，而那句话**不在** `_is_silence` 的判据里，
    却在 `is_bad_periodic_answer` 里。以前只查后者的场景是巡群，
    现在自主行动这几条路（查完补一条 / 私聊主动讲一条 / 看完视频记一条想法）
    一旦模型挂了，就会把这句文绉绉的兜底当真心话发给主人或写进她的知识库 ——
    内容是真的、人设是假的，比编内容更难发现。
    """
    t = str(text or "").strip()
    if not t or len(t) > int(max_chars):
        return False
    if _is_silence(t) or is_bad_periodic_answer(t):
        return False
    return True


@ceylan_runtime.limit_model
async def call_openclaw(messages, max_tokens=800, timeout=300, chat_fast=False, long_output=False,
                        deep=False, budget_s=None, internal=False, report=False, reply_profile=""):
    """Default text provider entry, including options consumed by the control layer."""
    return await model_calls.text(
        messages, max_tokens=max_tokens, timeout=timeout, chat_fast=chat_fast,
        long_output=long_output, deep=deep, budget_s=budget_s,
        legacy_url=qq_settings.OPENCLAW_URL, legacy_token=qq_settings.OPENCLAW_TOKEN,
    )


@ceylan_runtime.limit_model
async def call_mimo_vision(messages, max_tokens=800, timeout=300, chat_fast=False,
                           long_output=False, deep=False, internal=False, reply_profile="",
                           prefer_fast=False):
    """Vision provider entry with live bridge configuration."""
    return await model_calls.vision(
        messages, max_tokens=max_tokens, timeout=timeout, chat_fast=chat_fast,
        long_output=long_output, prefer_fast=prefer_fast,
        legacy_base_url=qq_settings.MIMO_VISION_BASE_URL, legacy_key=qq_settings.MIMO_VISION_API_KEY,
        legacy_model=qq_settings.MIMO_VISION_MODEL, legacy_thinking=qq_settings.VISION_ENABLE_THINKING,
    )


# 用户显式请求长文/写作的触发词（走完整小说文风链路）


async def _maybe_compact_member(group_id, speaker_id):
    """该人攒够消息就用 LLM 提炼一次档案（后台跑，不挡主流程）。"""
    try:
        import member_memory
        if member_memory.needs_compact(group_id, speaker_id):
            asyncio.create_task(
                member_memory.compact_member(group_id, speaker_id, qq_memory_workers._member_llm)
            )
    except Exception as e:
        print("[成员档案] 提炼调度失败 " + str(e)[:60], flush=True)


@ceylan_runtime.guard('')
@ceylan_runtime.serial_history
async def ask_openclaw(user_key, text, group_id=None, image_urls=None, context_note="", speaker_id=None, speaker_nick="", deep=False, speaker_sex="", attachments=None):
    """统一对话入口。

    context_note：临时附加上下文（如群里最近几句），只进提示词、不写入历史。
    这样自动接话/巡群/被@ 三条路径共用同一套人设、文风、记忆和历史。
    """
    prepare_started = time.monotonic()
    if qq_delivery._consent_blocks(group_id or speaker_id or str(user_key).replace('private-user-', ''),
                       'send_group_msg' if group_id else 'send_private_msg'):
        return '[[沉默]]'
    import trigger_ledger
    turn = qq_delivery._TURN_CONTEXT.get()
    trigger_ledger.capture('group:' + str(group_id) if group_id else
                           'private:' + str(speaker_id or str(user_key).replace('private-user-', '')),
                           turn.get("input_event_ids"))
    history = qq_history.histories[user_key]
    attachments = list(attachments or qq_delivery._TURN_CONTEXT.get().get('attachments') or [])
    image_urls = list(image_urls or [])
    repeated = qq_delivery._DELIVERED_IMAGES.get(user_key) or {}
    if (image_urls and all(time.time() - float(repeated.get(str(ref)) or 0) < 180 for ref in image_urls)
            and str(text).strip() in ("[图片]", "[表情]", "[动画表情]", "")):
        print("[会话裁决] 同一图片刚回应过，无新问题，不重复点评", flush=True)
        return "[[沉默]]"
    _sent_before = [c for r, c in list(history)[-12:] if r == "assistant"]
    if group_id:
        _sent_before = [str(m.get("text") or "") for m in
                        list(qq_history.group_message_cache.get(str(group_id), []))[-30:] if m.get("is_bot")]

    # 「你看」「这算不算」这种短句，图其实在上一条 —— 把那张图继承过来一起看。
    # 不继承的话她只看到两个字，只能回「图是收到了」，明明图就在上一句里。
    if not image_urls and _refers_to_image(text):
        _inherited = qq_vision.recent_image_for(user_key, group_id, speaker_id=speaker_id)
        if _inherited:
            image_urls = [_inherited]
            print("[视觉继承] 这句话在指刚才那张图，已带上一起看", flush=True)
    recent_history = list(history)
    if group_id is None:
        import history_log as _hl_pre
        previous = _hl_pre.last_ts(user_key) or qq_history._history_last_ts.get(user_key, 0.0)
        recent_history = prompt_context_builder.private_turn_history(
            history, _hl_pre.tail(user_key, n=qq_settings.MAX_HISTORY), previous, text,
        )
    # 群聊事实只从当前触发点之前的实录投影；跨人的群级历史不扩写检索查询。
    _dialogue_state = {}
    try:
        if group_id is not None:
            saved_dialogue = turn.get("dialogue_state")
            aliases = None if saved_dialogue else qq_group_activity._group_aliases(group_id)
            _dialogue_state = saved_dialogue or conversation_state.for_group_reply(
                group_id, qq_history.group_message_cache.get(str(group_id), ()), text,
                speaker_id=speaker_id, speaker_nick=speaker_nick,
                seq=turn.get("target_seq", turn.get("seq")), aliases=aliases,
            )
        else:
            _dialogue_state = conversation_state.for_private_reply(
                user_key, recent_history, text, speaker_id=speaker_id, speaker_nick=speaker_nick,
                bot_name=BOT_SELF_NAME, version=turn.get("version"),
            )
    except Exception as exc:
        print("[对话状态] 投影失败 " + type(exc).__name__, flush=True)
    _recall_q = text
    if group_id is None:
        try:
            _recall_q = qq_prompting.build_recall_query(recent_history, text) or text
        except Exception:
            pass

    # 群里出现的 B 站链接顺手排进后台队列（只匹配正则，不发请求）。
    # 放在这里是因为三条入站路径最后都汇到这一句，别处接不住。
    try:
        qq_video.bili_collect_links(text, "private" if not group_id else "group",
                           session="group:" + str(group_id) if group_id else str(user_key))
    except Exception:
        pass

    if not history or history[-1] != ("user", text):
        history.append(("user", text))
        import history_log as hl
        hl.append(user_key, "user", text)
        qq_history.touch_history(user_key)

    # 延迟记账起点：收到消息 → 答案就绪
    _t0 = time.time()
    import reply_latency
    timing = reply_latency.current()
    if timing is not None and image_urls:
        timing.kind = "vision"
    # 本轮她说出去的那句，填给后台补发的那条当判断依据
    _said = {"text": "", "delivered": False,
             "version": qq_delivery._TURN_VERSIONS.get(user_key, 0)}
    # 预处理分源计时：只测量、不改任何行为。定位 pre 到底花在哪几个读取源，
    # 只在总耗时超阈值时打一行，避免刷屏。拿到分解后再决定优化哪里。
    _pre_last = _t0
    _pre_laps = {}

    def _plap(_nm):
        nonlocal _pre_last
        _n = time.time()
        _pre_laps[_nm] = round(_n - _pre_last, 3)
        _pre_last = _n

    # 文风注入：水群走 chat（轻量：对话质感+口癖红线）；
    # 只有用户明确要「写小说/介绍设定/生成代码」才走 long（完整指纹+排版+范例）。
    # 不再按字数判断 —— 随手一句长消息不该被塞入 6000 字小说规范。
    directed = group_id is None or bool(turn.get("mentioned"))
    if timing is not None and group_id is not None:
        timing.route = "group_directed" if directed or turn.get("directed") else "group_proactive"
    greeting = qq_prompting._simple_greeting(text) if not image_urls and not attachments else ""
    if greeting:
        qq_delivery._PENDING_DELIVERIES[user_key] = {
            "text": greeting, "signal": _said, "user_text": text,
            "speaker_id": speaker_id, "speaker_nick": speaker_nick, "group_id": group_id,
            "reply_profile": "chat", "repeat_allowed": True,
        }
        qq_history.save_histories()
        return greeting
    _explicit_long = qq_prompting._wants_long_mode(text)
    _intent, _intent_info = qq_tool_requests._classify_intent(text)
    if _intent == "weather" and not _intent_info.get("side"):
        import weather_locations
        contact = weather_locations.named_location(weather_locations.load(), text)
        if contact:
            name, city = contact
            _intent_info.update(side="contact", contact=name,
                                city=city if qq_tool_requests._weather_owner(user_key, speaker_id, group_id) else "")
    if (directed or turn.get("directed")) and _intent == "weather" and _intent_info.get("side"):
        answer = await qq_tool_requests._answer_scoped_weather(text, _intent_info, user_key, speaker_id, group_id)
        if timing is not None:
            timing.kind = "weather"
        qq_delivery._PENDING_DELIVERIES[user_key] = {
            "text": answer, "signal": dict(_said, phase="answered"), "user_text": text,
            "speaker_id": speaker_id, "speaker_nick": speaker_nick, "group_id": group_id,
            "reply_profile": "task", "repeat_allowed": True,
        }
        qq_history.save_histories()
        return answer
    if _intent == "divine":
        import toolkit
        name = qq_tool_requests._tool_plan(text, speaker_id=speaker_id, group_id=group_id).get("tool") or "zhouyi"
        result = await toolkit.run_agent_tool(name, text,
            session="group:" + str(group_id) if group_id else str(user_key),
            visibility="group" if group_id else "private")
        answer = str(result.get("text") or "") if result.get("ok") else reply_policy.recover("owed_failed", intent="divine")
        if timing is not None:
            timing.kind = "divine"
        qq_delivery._PENDING_DELIVERIES[user_key] = {
            "text": answer, "signal": dict(_said, phase="answered"), "user_text": text,
            "speaker_id": speaker_id, "speaker_nick": speaker_nick, "group_id": group_id,
            "reply_profile": "task", "repeat_allowed": True,
        }
        qq_history.save_histories()
        return answer
    _lookup_requested = qq_lookup._explicit_lookup(text)
    _source_note = (qq_prompting._shared_video_context(text, "private:" + str(speaker_id))
                    if group_id is None and speaker_id and not _lookup_requested else "")
    _task_now = _intent != "chat" or _lookup_requested or _explicit_long
    # 这句是不是在问她自己的经历（纯正则，不碰库）。要在拼 system 层之前算好，
    # 下面那条【本轮指令】得跟着第二条 system 一起发出去。
    _self_ask = None
    try:
        import self_query as _sqm
        _self_ask = _sqm.classify(text)
    except Exception:
        _self_ask = None
    _search_scheduled = False
    messages, _intimate_mode, _flirt_now = prepare_system_messages(
        qq_prompting.get_system_prompt, text, group=group_id is not None, speaker_sex=speaker_sex,
        task=_task_now, explicit_long=_explicit_long,
        long_style=bool(_explicit_long and qq_prompting._LONG_STYLE_RE.search(text)),
        self_query=_self_ask, wants_group_burst=qq_prompting._wants_flirt_mode, style_policy=qq_delivery._style_policy,
        conversation_system=(qq_prompting.get_system_prompt if qq_prompting._is_own_name_ask(text)
                             else lambda: qq_prompting.get_system_prompt(conversational=True)),
    )

    _ctx_deps = {
        "build_group_memory_context": qq_memory_workers.build_group_memory_context,
        "dyn_facts_budget": qq_prompting._dyn_facts_budget,
        "covered_memory_texts": qq_memory_workers._covered_memory_texts,
        "build_group_context_text": qq_group_context.build_group_context_text,
        "image_reference_intent": image_reference_intent,
        "get_recent_group_image_urls": qq_vision.get_recent_group_image_urls,
        "active_group_limit": qq_settings.ACTIVE_GROUP_CONTEXT_LIMIT,
        "max_context_images": qq_settings.MAX_CONTEXT_IMAGES,
        "group_message_cache": qq_history.group_message_cache,
        "master_qq_ids": qq_settings.MASTER_QQ_IDS,
        "refers_to_image": _refers_to_image,
        "food_budget_hint": qq_prompting._food_budget_hint,
        "tail_budget_hint": qq_prompting._tail_budget_hint,
        "talk_level": qq_prompting._talk_level,
        "open_hint": qq_prompting._open_hint,
        "reply_tone_hint": qq_prompting._reply_tone_hint,
        "fatigue_hint": qq_prompting._fatigue_hint,
        "recent_topics": qq_prompting._recent_topics,
        "human_style_hint": qq_prompting._human_style_hint,
        "sticker_choice_hint": qq_delivery.sticker_choice_hint,
        "build_addressee_hint": qq_prompting.build_addressee_hint,
        "time_block": qq_prompting._time_block,
        "get_persona_context": qq_prompting.get_persona_context,
        "drop_stale_affection": _drop_stale_affection,
    }

    if group_id is not None:
        image_urls = prompt_context_builder.append_group_context_messages(
            messages, text=text, group_id=group_id, recall_q=_recall_q,
            deep=deep, explicit_long=_explicit_long, context_note=context_note,
            dialogue_state=_dialogue_state, image_urls=image_urls, deps=_ctx_deps,
        )

    _plap("group")
    _mem = (qq_history.private_memory_summary.get(user_key) or "").strip() if group_id is None else ""
    if _mem and not group_id:
        import knowledge_base
        _mem = "\n".join(line for line in _mem.splitlines()
                         if knowledge_base.looks_relevant(_recall_q, line, ""))[:600]
    if _mem:
        messages.append({
            "role": "system",
            "content": (
                "下面是你和这个人以前聊过的事情（长期记忆摘要）。"
                "回答时可以自然地用上，但别逐条复述、别报菜名。\n\n" + _mem
            ),
        })
        try:
            import memory_usage as _mu
            _mu.note("private_summary", [_mu.key_private(user_key)], query=text,
                     injected_chars=len(_mem), candidates=1,
                     scene=("group" if group_id else "private"))
        except Exception:
            pass

    _scene = "group" if group_id else "private"
    _session = ("group:" + str(group_id) if group_id else str(user_key))
    import vision_notes
    _visual_only = bool(image_urls and vision_notes.image_only(text))
    _plap("priv")
    pixel_urls, _meaning_card = await qq_vision._image_reply_material(text, image_urls,
                                                            scene=_scene, session=_session)
    _long_hint = ""
    if _explicit_long:
        _long_hint = (
            "这轮要成篇输出：该展开就展开，不要一两句打发。"
            "介绍设定就分层讲清楚；写故事就完整推进；给代码就给可运行的完整代码块并简要说明。"
            "直接给结果，不要问“要不要我继续”。"
        )
    _img_hint = prompt_context_builder.build_image_hint(
        text=text, image_urls=image_urls, pixel_urls=pixel_urls,
        meaning_card=_meaning_card, scene=_scene, session=_session,
    )

    _home_city = qq_tool_requests._home_city_name()
    _amb_hint, _home_weather_handled, _home_ambient_handled = prompt_context_builder.build_ambient_hints(
        text=text, intent=_intent, intent_info=_intent_info, home_city=_home_city,
        user_key=user_key, self_ask=_self_ask, explicit_lookup_fn=qq_lookup._explicit_lookup,
    )

    _LOOKUP_AFTER = os.getenv("SLOW_LOOKUPS", "after_reply").strip().lower() == "after_reply"
    _console_only = str(user_key).startswith(("whisper", "wish-"))
    _slow_kind = ""
    if _home_weather_handled or _home_ambient_handled:
        _slow_kind = ""
    elif _intent == "weather":
        _slow_kind = "weather"
    elif (_intent in ("chat", "request") and not qq_lookup._file_tool(text)
          and not _flirt_now and not _intimate_mode and not _explicit_long
          and not image_urls and qq_prompting._should_web_search(text)
          and (_lookup_requested or qq_prompting._needs_fresh_info(text))):
        _slow_kind = "search"
    if _console_only:
        # The console queue owns its reply. It cannot inherit deferred QQ delivery.
        _slow_kind = ""
    if _slow_kind:
        if timing is not None:
            timing.kind = _slow_kind
        _route = qq_lookup._slow_lookup_route(_slow_kind, directed)
        if _route == "reply":
            return qq_lookup._begin_lookup(user_key, text, group_id, speaker_id, speaker_nick,
                                 _slow_kind, _intent_info, _said,
                                 context=qq_prompting.build_recall_query(recent_history, text, max_chars=1200))
        if _route == "silent":
            qq_transport._spawn(qq_lookup._lookup_then_reply(user_key, text, group_id, speaker_id, speaker_nick,
                                      "search", _intent_info, said=None,
                                      context=qq_prompting.build_recall_query(recent_history, text, max_chars=1200),
                                      silent=True))
            print("[本轮路由] 静默查询写知识库（不回复）：" + str(text)[:24], flush=True)

    if (_LOOKUP_AFTER and (_explicit_long or _flirt_now or deep)
            and not _slow_kind and not qq_lookup._file_tool(text)):
        if await qq_lookup._hold_bubble(group_id, speaker_id, qq_lookup._LONG_HOLD, user_key):
            print("[延迟预算] 长文/认真答先回一句接住", flush=True)

    _tool_hint = ""
    if (_console_only and _lookup_requested and _intent in ("chat", "request")
            and not attachments and not qq_lookup._file_tool(text) and qq_prompting._should_web_search(text)):
        import web_search
        try:
            result = await asyncio.wait_for(web_search.verified_search(
                text, session=str(user_key), visibility="private"), 12)
            _tool_hint = web_search.build_search_block(result.get("results"))
        except TimeoutError:
            print("[悄悄话] 查询超过预算", flush=True)
        if not _tool_hint:
            _tool_hint = "\n这次查询没有得到能回答当前问题的资料。直接说明没有查到，别编结论。"
    elif _slow_kind or _home_weather_handled:
        pass
    elif _intent == "weather":
        _city = (_intent_info or {}).get("city") or _home_city
        _got = await qq_tool_requests._fetch_weather(_city,
                session='group:' + str(group_id) if group_id else str(user_key),
                visibility='group' if group_id else 'private')
        _tool_hint += qq_tool_requests._weather_prompt(_city, _got)
        print("[天气] %s -> %s" % (_city, "查到" if _got else "没查到"), flush=True)
    elif _intent == "summary":
        _tool_hint += qq_tool_requests._summary_prompt(group_id)
        print("[总结] 已备好最近的聊天内容", flush=True)
    elif _intent == "request":
        _done = False
        try:
            if _LOOKUP_AFTER and qq_lookup._file_tool(text) and attachments:
                if await qq_lookup._hold_bubble(group_id, speaker_id, (
                        "这得把文件过一遍，我啃一下，等等呐。",
                        "唔……这个要一段段看，别急，我在办。",
                        "文件我收着了，翻完就来。"), user_key):
                    print("[延迟预算] 文件类工具先回一句接住", flush=True)
        except Exception:
            pass
        try:
            import toolkit as _tk2
            _rk = _tk2.pick_agent_tool(text)
            if _rk in ("video", "excel"):
                _kind = 'video' if _rk == 'video' else 'file'
                _url = next((str(a.get('ref') or '') for a in attachments
                             if a.get('kind') == _kind), '')
                _tlabel = _tk2.TOOLS[_rk]["name"]
                if _url:
                    _input = _url if _rk == 'video' else text + '\n文件地址：' + _url
                    _rres = await _tk2.run_agent_tool(_rk, _input,
                        session='group:' + str(group_id) if group_id else str(user_key),
                        visibility='group' if group_id else 'private')
                    if not _rres.get("ok") and _rk == "video" and _tk2.agent_fallback_enabled():
                        print("[工具] 视频主用失败，换备用", flush=True)
                        _rres = await _tk2.run_agent_tool("video2", _url,
                            session='group:' + str(group_id) if group_id else str(user_key),
                            visibility='group' if group_id else 'private')
                    _tool_hint += _tk2.build_block(_rk, _rres, text)
                    _done = True
                else:
                    _tool_hint += ("\n\n【对方想让你处理" + _tlabel + "，但没发文件】\n"
                                    "别编内容。让他先把文件发给你。\n")
                    _done = True
            elif _rk and _rk not in ("tarot", "zhouyi", "fortune"):
                _rres = await _tk2.run_agent_tool(_rk, text,
                    session='group:' + str(group_id) if group_id else str(user_key),
                    visibility='group' if group_id else 'private')
                _tool_hint += _tk2.build_block(_rk, _rres, text)
                _done = True
        except Exception as _re:
            print("[工具] 办事路由失败 " + type(_re).__name__, flush=True)
        if not _done:
            _tool_hint += (
                "\n\n【对方在请你办事 · 认真办】\n"
                "这是具体的请求，不是闲聊。能查就去查，能算就去算，"
                "别用「我不知道」或一句俏皮话糊弄过去。\n")

    _hints = prompt_context_builder.build_turn_hints(
        text=text, user_key=user_key, group_id=group_id,
        speaker_id=speaker_id, speaker_nick=speaker_nick,
        recall_q=_recall_q, history=recent_history, dialogue_state=_dialogue_state,
        context_note=context_note, explicit_long=_explicit_long,
        flirt_now=_flirt_now, intimate_mode=_intimate_mode, task_now=_task_now,
        mentioned=bool(qq_delivery._TURN_CONTEXT.get().get("mentioned")),
        image_urls=image_urls, pixel_urls=pixel_urls,
        source_note=_source_note, self_ask=_self_ask, deps=_ctx_deps, lap_fn=_plap,
        ingress_event_ids=turn.get("input_event_ids") or (),
    )
    _fresh_hint = _amb_hint + _tool_hint + _hints["fresh_hint"]
    _sticker_hint = _hints["sticker_hint"]
    _addr_hint = _hints["addr_hint"]
    _aff_hint = _hints["aff_hint"]
    _ctx_hint = _hints["ctx_hint"]
    _time_hint = "" if _visual_only else _hints["time_hint"]
    _persona_context = _hints["persona_context"]
    _life_hint = "" if _visual_only else _hints["life_hint"]
    _avoid_hint = _hints["avoid_hint"]
    _life_rule = _hints["life_rule"]
    _active_memory = _hints["active_memory"]
    _memory_manifest = _hints["memory_manifest"]
    _expression_source = _hints["expression_source"]

    # Use the same scoped delivery history as the novelty guard on every transport.
    import chat_expression
    import style_engine
    import tingxian
    from tingxian.evidence import state_hint, verified_recall
    from tingxian import hosted_reply
    ordinary_chat = not (_task_now or _self_ask or _intimate_mode or _flirt_now
                         or image_urls or attachments) and style_engine.effective_settings()["enabled"]
    expression_hint = chat_expression.turn_hint(text, _sent_before) if ordinary_chat else ""
    ordinary_recall = (not (_task_now or _intimate_mode or _flirt_now or image_urls or attachments)
                       and (_self_ask or {}).get("kind") == "recall")
    recall_evidence = _active_memory.get("selected") or ()
    supported_recall = ""
    if ordinary_recall and directed and not (deep or _explicit_long):
        from self_query import repair_mentioned_recall
        supported_recall = repair_mentioned_recall(text, "", recall_evidence)
    same_partner = ()
    if ordinary_chat or ordinary_recall:
        if group_id is None:
            same_partner = [body for role, body in recent_history if role == "user"]
        else:
            live_turns = _dialogue_state.get("turns") or ()
            relevant_ids = set((_dialogue_state.get("topic") or {}).get("event_ids") or ())
            same_partner = [row["text"] for row in live_turns[:-1] if
                            row["speaker_role"] == "human" and row["speaker_id"] == str(speaker_id)
                            and (ordinary_recall or row["event_id"] in relevant_ids)][-8:]
    expression_frame = tingxian.interpret_turn(text, same_partner) if ordinary_chat else None
    fact_hint = state_hint(text,[*same_partner,text]) if ordinary_chat or ordinary_recall else ""
    use_candidates = (expression_frame is not None and expression_frame.act != "literal"
                      and not (deep or _explicit_long or pixel_urls))

    turn_context = compose_turn_context(
        text=text,
        plan=_hints["plan_rendered"],
        addressing=(_addr_hint, _aff_hint),
        scene=(_ctx_hint, _time_hint),
        evidence=(
            qq_vision._img_reaction_hint(text) if image_urls else "",
            _art_subject_hint(text),
            _attribution_hint(text) if not _dialogue_state or
            (_dialogue_state.get('correction') or {}).get('status') == 'normal' else "",
            ("\n\n" + conversation_state.render_support(_dialogue_state)
             if _dialogue_state and (_dialogue_state.get("correction") or {}).get("status") == "normal"
             and (_dialogue_state.get("focus") or {}).get("self_insert_risk")
             else ""),
            _img_hint,
            _long_hint,
        ),
        style=(_sticker_hint, _fresh_hint, _avoid_hint, expression_hint,
               tingxian.planning_hint(expression_frame) if expression_frame else "", fact_hint,
               hosted_reply.CANDIDATE_HINT if use_candidates else ""),
        memory=(_persona_context, _life_hint),
        experience_rule=_life_rule,
    )

    messages.append({"role": "system", "content": turn_context})
    if group_id is None:
        messages.extend({"role": role, "content": content} for role, content in recent_history)
    messages.append({"role": "user", "content": await qq_vision.build_user_content(text, image_urls=pixel_urls)})

    # 水群(chat)走非思考模式：秒回、不被思考吃光 token、人设更稳；
    # 长文(long)才开思考，用于认真写东西的场合。
    # 思考阀门：只看「用户是不是明确要成篇东西」，跟字数无关。
    # 以前用 style_mode 判断，导致随手一句 40 字的话也被当成写长文，
    # 开思考 + 塞 6000 字文风，慢得不像水群。
    chat_fast = True
    long_output = _explicit_long
    if long_output:
        chat_fast = False
    req_tokens = 3800 if long_output else (420 if _flirt_now or _intimate_mode else 800)
    if use_candidates:
        req_tokens = 200
    elif ordinary_recall and not (long_output or deep):
        req_tokens = 320
    _reply_profile = 'long' if long_output else (_intimate_mode or ('task' if _task_now else 'chat'))

    # 先落一份「她真的看到的提示词」快照，再决定走哪条模型路。
    # 放在这里是因为到这里 messages 已经拼完（system + 注入层 + 历史 + 这一句），
    # 后面只是选通道，不会再改内容。
    try:
        remember_prompt_snapshot(
            messages, "group" if group_id else "dm",
            str(group_id) if group_id else str(user_key),
            "long" if long_output else "chat")
    except Exception as _pse:
        print("[提示词快照] 跳过 " + type(_pse).__name__, flush=True)

    # A03/A04：把本轮实际入选的记忆块绑到最终请求；记录失败不影响回复。
    try:
        import memory_manifest as _mmf
        _selected = list(_memory_manifest.get("selected") or [])
        _selected.extend(_active_memory.get("selected") or [])
        if _ctx_hint:
            _selected.append({"id": "context:" + _mmf.digest(user_key)[:12],
                              "kind": "context", "text": _ctx_hint,
                              "score": 4, "source": "conversation"})
        _prov = _active_memory.get('provenance') or {}
        _mmf.record("group" if group_id else "dm", user_key, messages, _selected,
                    (_memory_manifest.get('dropped') or []) + (_active_memory.get('dropped') or []),
                    runtime={'status':_active_memory.get('status','degraded'),
                             'transport':'direct_chat' if timing and timing.scope == 'direct_chat'
                                         else ('group' if group_id is not None else 'private'),
                             'queries':_prov.get('queries') or [], 'filtered':_prov.get('filtered') or {},
                             'paths':_active_memory.get('paths') or [],
                             'degradation':_active_memory.get('degradation') or [],
                             'pipeline':_prov.get('pipeline',''),
                             'dialogue_projected':bool(_dialogue_state),
                             'expression_source':_expression_source,
                             'correction':(_dialogue_state.get('correction') or {}).get('status','normal')})
    except Exception as _mme:
        print("[记忆清单] " + type(_mme).__name__, flush=True)

    # 延迟预算：水群这类短回复要赶在 REPLY_BUDGET_MS 内出答案。
    # 预算只管"快车道"：长文、暧昧、真要看原图、云端工具本来就该慢，
    # 那些路径靠的是先回一句把人接住，不是靠砍超时。
    # 用 pixel_urls 而不是 image_urls：表情包这轮已经不传图了，
    # 它就是普通的一句话，没有理由被排除在预算之外。
    strict_chat = (ordinary_chat or ordinary_recall) and not deep
    import reply_recovery
    recovering = timing is not None and timing.recovering
    if strict_chat and not long_output and timing is not None and timing.on_short_chat is not None:
        timing.on_short_chat()
    _generation_deadline = None
    _budget_s = 0.0
    _rewrite_deadline = None
    try:
        import deadline_budget as _db0
        import reply_latency as _rl0
        if chat_fast and not pixel_urls and not long_output:
            _timing0 = _rl0.current()
            _ingress = (_timing0.arrival if _timing0 is not None
                        else time.monotonic() - max(0.0, time.time() - _t0))
            _budget = _db0.DeadlineBudget(ingress_mono=_ingress,
                                          first_limit=_rl0.budget_seconds())
            if strict_chat:
                _generation_deadline = _ingress + _rl0.FULL_REPLY_LIMIT_S - _budget.reserve_send_s
                if recovering:
                    _generation_deadline = min(_ingress + reply_recovery.LIMIT_SECONDS - _budget.reserve_send_s,
                                               time.monotonic() + reply_recovery.ATTEMPT_SECONDS)
            else:
                _budget_s = max(float(os.getenv("MIN_GEN_BUDGET_S", "6.0")), _budget.remaining_for_generation())
            _rewrite_deadline = _ingress + _budget.first_limit - _budget.reserve_send_s
            if supported_recall and _generation_deadline is not None:
                _generation_deadline = min(_generation_deadline, _rewrite_deadline)
    except Exception:
        _budget_s = 0.0

    _plap("persona")
    _pre_total = time.time() - _t0
    # 阈值可配置：默认 0.8s 只在明显变慢时出声，避免刷屏；
    # 排查 prepare 内部热点时用 PRE_TIMING_THRESHOLD_S=0.05 拿到完整分解。
    if _pre_total > float(os.getenv("PRE_TIMING_THRESHOLD_S", "0.8")):
        print("[pre计时] total=%.2fs %s" % (_pre_total, _pre_laps), flush=True)
    generation_started = time.monotonic()
    model_token = reply_latency.model_timing.set(timing)
    try:
        if pixel_urls and qq_settings.USE_DIRECT_MIMO_VISION:
            answer = await call_mimo_vision(messages, max_tokens=max(int(req_tokens), 1200),
                                           timeout=300,
                                           chat_fast=chat_fast,
                                           deep=deep, long_output=long_output,
                                           reply_profile=_reply_profile)
        elif _generation_deadline is not None:
            remaining = _generation_deadline - time.monotonic()
            if remaining > 0:
                try:
                    answer = await asyncio.wait_for(call_openclaw(
                        messages, max_tokens=req_tokens, timeout=remaining, chat_fast=True,
                        deep=False, long_output=False, budget_s=remaining, reply_profile=_reply_profile),
                        remaining)
                except asyncio.TimeoutError:
                    answer = reply_policy.NETWORK_ERROR if directed else "[[沉默]]"
            else:
                answer = reply_policy.NETWORK_ERROR if directed else "[[沉默]]"
            if reply_policy.is_degraded_reply(answer):
                print("[整轮交付] generation_unavailable", flush=True)
        else:
            answer = await call_openclaw(messages, max_tokens=req_tokens,
                                         timeout=(_budget_s or 300), chat_fast=chat_fast,
                                         deep=deep, long_output=long_output,
                                         budget_s=_budget_s, reply_profile=_reply_profile)
    finally:
        reply_latency.model_timing.reset(model_token)
    revision_started = time.monotonic()
    if use_candidates:
        answer = hosted_reply.choose_reply(answer, text, _sent_before, same_partner, messages,
                                           dialogue_state=_dialogue_state)
    deliberate_silence = reply_recovery.declined(text)
    if recovering and "[[" in str(answer or ""):
        answer = ""
    if echoes_prompt(answer, messages):
        print("[回复管道] 生成稿含提示词回显，已拦截", flush=True)
        answer = ""
    if pixel_urls:
        qq_vision._note_at_ingest(pixel_urls, _session, sensitive=not group_id)

    try:
        qq_prompting._mark_talk(user_key)
    except Exception:
        pass
    # 表情包标记：先于统一清洗提取，避免 [[斗图]] 被过滤
    _clean, _want = qq_delivery.parse_sticker_marker(answer or "") if _sticker_hint else (answer, "")
    if _sticker_hint and _clean != str(answer or "").strip():
        answer = _clean
        if _want or prompt_context_builder.wants_sticker(text):
            qq_delivery.STICKER_WISH[user_key] = _want or True
            print("[表情包] 模型选了回应表情", flush=True)

    # 她遇到不知道的事：先于统一清洗提取 [[查: ...]]
    try:
        import web_search
        from tool_intent import request_text as _request_text, network_forbidden, local_state_query
        _q, _cleaned = (('', answer) if _task_now and not _lookup_requested and not _source_note
                        else web_search.extract_search(answer))
        if _q:
            answer = _cleaned
            if _source_note and not _cleaned.strip():
                answer = _source_note.split("。视频笔记：", 1)[0].replace("此前分享的", "我之前分享的", 1) + "。"
            if (_console_only or network_forbidden(text) or _search_scheduled or _slow_kind or _intent not in ('chat', 'request')
                    or local_state_query(text) or qq_prompting._is_social_question(text) or qq_prompting._is_pure_social(text)
                    or qq_prompting._is_own_name_ask(text) or _source_note or not _request_text(text)):
                print('[搜索] 标记已移除：已有查询或本轮不允许联网', flush=True)
            elif directed and qq_prompting._is_question(text) and not _cleaned.strip():
                if timing is not None:
                    timing.kind = "search"
                return qq_lookup._begin_lookup(user_key, text, group_id, speaker_id, speaker_nick,
                                     'search', {'preferred': _q}, _said,
                                     context=qq_prompting.build_recall_query(recent_history, text, max_chars=1200))
            else:
                qq_transport._spawn(qq_lookup._lookup_then_reply(
                    user_key, text, group_id, speaker_id, speaker_nick,
                    'search', {'preferred': _q}, said=None,
                    context=qq_prompting.build_recall_query(recent_history, text, max_chars=1200),
                    silent=True))
                print("[搜索] 她顺手查（静默写库，不回复）：" + str(_q)[:24], flush=True)
    except Exception as _se:
        print("[搜索] 失败 " + type(_se).__name__ + ": " + str(_se)[:80], flush=True)

    if group_id is not None and speaker_id:
        await _maybe_compact_member(group_id, speaker_id)

    # ── 统一后置清洗与单次改写门（reply_postprocess）──
    post_context = {
        "text": text,
        "messages": messages,
        "history": recent_history,
        "group_id": group_id,
        "speaker_id": speaker_id,
        "speaker_nick": speaker_nick,
        "session": _session,
        "dialogue_state": _dialogue_state,
        "directed": directed,
        "is_question_fn": qq_prompting._is_question,
        "long_output": long_output,
        "task_now": _task_now,
        "self_ask": _self_ask,
        "image_urls": image_urls,
        "sent_before": _sent_before,
        "ordinary_chat": ordinary_chat,
        "candidate_mode": use_candidates,
        "expression_frame": expression_frame,
        "expression_user_turns": same_partner,
        "recent_human": ([row["text"] for row in _dialogue_state["turns"][-12:]
                          if row["speaker_role"] == "human"]
                         if group_id is not None and _dialogue_state
                         else qq_group_context._recent_human_texts(group_id, user_key)),
        "speaker_names": qq_group_context._speaker_names(group_id),
        "call_model": call_openclaw,
        "novel_fn": qq_history._novel_answer,
        "fix_inversion_fn": _fix_self_other_inversion,
        "scrub_tail_fn": qq_prompting._scrub_tail_trope,
        "is_placeholder_fn": qq_prompting._is_placeholder_answer,
        "build_group_recent_fn": qq_group_context.build_group_recent_text,
        "max_llm_rewrites": 0 if recovering or supported_recall else 1,
        "rewrite_deadline": _rewrite_deadline,
    }
    answer, _pp_trace = await reply_postprocess.run(answer, post_context)
    if supported_recall and not _is_silence(answer):
        verified = (repair_mentioned_recall(text, answer, recall_evidence)
                    if reply_recovery.usable(answer) else supported_recall)
        if verified != answer:
            answer = verified
            _pp_trace["outcome"] = "ok"
            _pp_trace["guards"].append("supported_named_recall")
    if strict_chat and directed and deliberate_silence:
        answer = "[[沉默]]"
    if timing is not None and _pp_trace["outcome"] == "recovered":
        timing.degraded = True
    if (timing is not None and directed and strict_chat and not long_output and not recovering
            and not deliberate_silence and (timing.degraded or not reply_recovery.usable(answer))):
        async def regenerate(timeout):
            draft = await call_openclaw(messages, max_tokens=req_tokens, timeout=timeout,
                                        chat_fast=True, budget_s=timeout, reply_profile=_reply_profile)
            if use_candidates:
                draft = hosted_reply.choose_reply(draft, text, _sent_before, same_partner, messages,
                                                  dialogue_state=_dialogue_state)
            if not reply_recovery.usable(draft) or "[[" in draft:
                return ""
            revised, trace = await reply_postprocess.run(draft, {**post_context, "max_llm_rewrites": 0})
            return revised if trace["outcome"] == "ok" else ""

        timing.recover = regenerate

    if image_urls:
        answer = vision_notes.grounded_reaction_reply(answer, text, _meaning_card, group=bool(group_id))
    if answer and not _is_silence(answer):
        try:
            qq_prompting._open_record(answer)
            for topic in ("虾", "白饭", "黄焖鸡", "尾巴", "抽卡", "画画", "唱歌"):
                if topic in answer:
                    qq_prompting._fatigue_touch(topic)
        except Exception:
            pass
    if image_urls and answer and not _is_silence(answer):
        try:
            qq_vision._record_image_reply(_session, image_urls, answer)
        except Exception:
            pass

    if _intimate_mode or _flirt_now:
        qq_delivery.FLIRT_BURST.pop(user_key, None)
        if answer and not _is_silence(answer):
            if _intimate_mode:
                try:
                    import intimacy_mode
                    _ilines = intimacy_mode.prepare_lines(answer, _intimate_mode)
                    if _ilines:
                        answer = "\n".join(_ilines)
                        qq_delivery.FLIRT_BURST[user_key] = {
                            "ts": time.time(), "lines": _ilines,
                            "kind": "intimate", "gap": 0.55,
                        }
                except Exception as _ie2:
                    print("[亲密连发] 准备失败 " + type(_ie2).__name__, flush=True)
            else:
                import intimacy_mode
                _flines = intimacy_mode.prepare_lines(answer, "intimate", max_lines=3)
                if len(_flines) <= 2 and len(str(answer)) > 40:
                    _raw_fl = " ".join(_flines)
                    _flines = [p.strip() for p in re.split(r"(?<=[。！？!?~～…，,])", _raw_fl) if p.strip()]
                    _flines = [x for x in _flines if len(x) >= 3]
                if _flines:
                    _max_fl = int(qq_delivery._style_policy().get("flirt_max_lines") or qq_delivery.FLIRT_BURST_MAX_LINES)
                    qq_delivery.FLIRT_BURST[user_key] = {"ts": time.time(), "lines": _flines[:_max_fl]}

    _said.update(text=str(answer or ""), phase="answered")
    if answer and not _is_silence(answer):
        qq_delivery._PENDING_DELIVERIES[user_key] = {
            "text": str(answer), "signal": _said,
            "images": list(image_urls),
            "user_text": text, "speaker_id": speaker_id,
            "speaker_nick": speaker_nick, "dialogue_state": _dialogue_state,
            "group_id": group_id, "reply_profile": _reply_profile,
            "repeat_allowed": answer == qq_prompting._DIRECT_ANSWER_FALLBACK or verified_recall(text,answer,same_partner),
        }
    qq_history.save_histories()
    # 对话变长就压缩成长期记忆，让上下文窗口能一直滚动下去
    # 【延迟】压缩本身是一次摘要调用（最长 120s），绝不能挡在这轮回复前面。
    # 改后台：compact_private_memory 现在按"当下"的 deque 尾部重建，
    # 压缩期间新追加的轮次不会被抹掉。
    try:
        if len(history) >= qq_history.PRIVATE_MEMORY_COMPACT_AFTER:
            qq_transport._spawn(qq_history.compact_private_memory(user_key))
    except Exception as _e:
        print("[长期记忆自动压缩异常] " + str(_e)[:100], flush=True)

    if timing is not None:
        timing.kind = ("long" if long_output else
                       ("vision" if image_urls else (_intent or "chat")))
        timing.expected = str(answer or "").strip()
        timing.preparation_started = prepare_started
        timing.ready_at = time.monotonic()
        timing.pre = generation_started - prepare_started
        timing.model = revision_started - generation_started
        timing.post = timing.ready_at - revision_started

    if group_id is not None and _dialogue_state:
        try:
            import group_thread as _gt_rec
            import group_thread_store as _gt_store
            _plan_rec = _dialogue_state.get("group_plan") or {}
            _has_signal = bool(_plan_rec)
            if not _has_signal:
                _gt_lex = _gt_rec._active_lexicons()
                _has_signal = any(
                    _gt_rec._activity(r, _gt_lex)
                    for r in (_dialogue_state.get("turns") or ())[-6:]
                    if r.get("speaker_role") == "human"
                )
            if _has_signal:
                _tr_elapsed = (time.monotonic() - revision_started) * 1000
                _gt_store.record_trace(
                    group_id=group_id,
                    dialogue_state=_dialogue_state,
                    aliases=(aliases if aliases is not None else qq_group_activity._group_aliases(group_id)),
                    final_reply=answer,
                    guards=_pp_trace.get("guards") or (),
                    repaired=("group_plan_conflict" in (_pp_trace.get("guards") or ())),
                    elapsed_ms=_tr_elapsed,
                )
        except Exception:
            pass

    return answer
