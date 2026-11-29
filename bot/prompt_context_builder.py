# -*- coding: utf-8 -*-
"""Fault-isolated prompt context assembly extracted from ask_openclaw().

Each optional memory/style/ambient subsystem runs in its own isolated try/except
so one failing store never crashes the main reply pipeline.
"""
import os
import re
import time

import conversation_state


def append_group_context_messages(
    messages: list,
    *,
    text: str,
    group_id,
    recall_q: str,
    deep: bool,
    explicit_long: bool,
    context_note: str,
    dialogue_state: dict,
    image_urls: list,
    deps: dict,
) -> list:
    """Append deduplicated group facts, clean dialogue stream, and inherit group images."""
    updated_images = list(image_urls or [])
    memory_context = ""
    try:
        memory_context = deps["build_group_memory_context"](
            group_id, query=recall_q, budget=deps["dyn_facts_budget"](recall_q)
        )
    except Exception as exc:
        print("[群长期记忆] 读取失败 " + type(exc).__name__, flush=True)

    degraded = False
    try:
        import recall_link as _rlk
        if _rlk.ENABLED and memory_context.strip():
            before = len(memory_context)
            facts_cap = int(os.getenv("GROUP_FACTS_CONTEXT_CHARS", "1600"))
            if not deep and not explicit_long:
                facts_cap = min(facts_cap, 950)
            memory_context = _rlk.dedupe_lines(
                memory_context, deps["covered_memory_texts"](), budget=facts_cap
            )
            degraded = memory_context == _rlk.NO_MEMORY_MARK
            if degraded:
                print("[去重] 群事实与更高优先级的档案全部重合，本轮不带群记忆", flush=True)
            elif len(memory_context) < before:
                print("[去重] 群事实块瘦了 %d 字" % (before - len(memory_context)), flush=True)
    except Exception as exc:
        print("[去重] 跳过 " + type(exc).__name__, flush=True)

    if memory_context.strip() and not degraded:
        messages.append({
            "role": "system",
            "content": (
                "下面是当前QQ群的长期压缩记忆。"
                "它不是完整聊天记录，而是较长时间范围内沉淀下来的背景信息。"
                "你回答时可以参考它，但不要逐字复述。\n\n"
                + memory_context
            ),
        })

    try:
        limit = int(deps.get("active_group_limit") or 16)
        group_context = (
            conversation_state.render_dialogue_stream(dialogue_state, max_turns=limit)
            if dialogue_state
            else ("" if context_note else deps["build_group_context_text"](group_id, limit=limit))
        )
    except Exception:
        group_context = ""

    if group_context.strip():
        messages.append({
            "role": "system",
            "content": (
                "下面是当前QQ群最近聊天缓存，包含群友消息，也可能包含你自己之前说过的话。"
                "「（图：…）」是那张图的意思（你已经看懂了）；「图片数=N」是带过图但没读懂。"
                "标着「（你）」的就是你自己发的话——接着自己刚说过的话往下说，"
                "别把自己的话当别人说的、也别否认自己刚说过。"
                "你回答当前用户时要参考这些上下文，避免重复自己刚刚说过的话，"
                "也不要把缓存逐字复述出来。\n\n"
                + group_context
            ),
        })

    try:
        if not updated_images and deps["image_reference_intent"](text):
            updated_images = deps["get_recent_group_image_urls"](
                group_id, limit_msgs=30, max_images=deps.get("max_context_images", 2)
            )
    except Exception:
        pass

    return updated_images


def append_private_history_messages(
    messages: list,
    *,
    text: str,
    history,
    hist_tail_rows: list,
    prev_hist_ts: float,
    is_silence_fn,
) -> None:
    """Append private chat turns with a 2-hour temporal discontinuity marker."""
    past = list(history)
    if past and past[-1] == ("user", text):
        past = past[:-1]
    now_hist = time.time()
    split_idx = None
    if len(hist_tail_rows) >= 2:
        offset = len(past) - len(hist_tail_rows)
        for ri in range(1, len(hist_tail_rows)):
            t0_r = float(hist_tail_rows[ri - 1].get("ts") or 0.0)
            t1_r = float(hist_tail_rows[ri].get("ts") or 0.0)
            if t0_r and t1_r and (t1_r - t0_r) >= 7200:
                cand_idx = offset + ri
                if 0 < cand_idx <= len(past):
                    split_idx = cand_idx
    if split_idx is None and prev_hist_ts and (now_hist - float(prev_hist_ts)) >= 7200 and past:
        split_idx = len(past)
    gap_note = (
        "（时间分割：上面的历史对话发生在较早之前（超过两小时），切勿把旧对话里提到过的图片、"
        "照片或情绪当成对方刚刚发给你的；只以分割线之后、尤其是对方本轮实际发来的消息为准。）"
    )
    for pi, (role, content) in enumerate(past):
        if split_idx is not None and pi == split_idx:
            messages.append({"role": "system", "content": gap_note})
        if not is_silence_fn(content):
            c_txt = "[之前发过一张图]" if (role == "user" and str(content).strip() == "[图片]") else content
            messages.append({"role": role, "content": c_txt})
    if split_idx == len(past) and past:
        messages.append({"role": "system", "content": gap_note})


def build_image_hint(*, text: str, image_urls, pixel_urls, meaning_card: str, scene: str, session: str) -> str:
    """Combine meaning cards, fresh vision notes, and recognized image identities."""
    note_hint = ""
    try:
        import vision_notes as _vn2
        bits = []
        for u in pixel_urls:
            nt = _vn2.note_for(u, scene=scene, session=session)
            if nt:
                rendered = _vn2.render_for_prompt(nt, scene=scene)
                if rendered:
                    bits.append(rendered)
        if bits:
            note_hint = "\n" + "\n".join(bits[:2])
    except Exception:
        pass

    img_hint = ""
    if meaning_card:
        img_hint += "\n" + meaning_card
    if note_hint:
        img_hint += note_hint

    try:
        import image_identity as _ii
        _ii.learn_from_message(text, bool(image_urls or pixel_urls))
        idh = _ii.hint_for(" ".join([str(text or ""), str(note_hint or ""), str(meaning_card or "")]))
        if idh:
            img_hint += "\n" + idh
    except Exception as exc:
        print("[身份层] " + type(exc).__name__, flush=True)
    return img_hint


def build_ambient_hints(
    *,
    text: str,
    intent: str,
    intent_info: dict,
    home_city: str,
    user_key: str,
    self_ask,
    explicit_lookup_fn,
) -> tuple[str, bool, bool]:
    """Inject cached home-city weather and local ambient events without slow lookups."""
    hint = ""
    home_weather_handled = False
    home_ambient_handled = False
    try:
        import life_line as _ll_amb
        req_city = (intent_info or {}).get("city") or home_city
        if intent == "weather" and req_city == home_city:
            amb_w = _ll_amb.get_ambient_weather()
            if amb_w:
                home_weather_handled = True
                hint += "\n\n" + _ll_amb.render_ambient_weather_block(amb_w, _ll_amb.get_ambient_local())
                print("[生活线] 使用已缓存的%s实况天气直接作答，不调用天气工具" % home_city, flush=True)
        if (
            not home_weather_handled
            and not explicit_lookup_fn(text)
            and _ll_amb.asks_about_home_ambient(text, home_city=home_city)
        ):
            amb_blk = _ll_amb.render_ambient_block(
                include_weather=True,
                include_local=True,
                include_today_lives=(self_ask is None),
                session_id=str(user_key),
            )
            if amb_blk:
                home_ambient_handled = True
                hint += "\n\n" + amb_blk
                print("[生活线] 注入居住地环境与本地近况，不走外部搜索", flush=True)
    except Exception as exc:
        print("[生活线] 环境实况注入失败 " + type(exc).__name__, flush=True)
    return hint, home_weather_handled, home_ambient_handled


def _build_addressing_hint(group_id, speaker_id: str, speaker_nick: str, text: str, deps: dict) -> str:
    addr_hint = ""
    try:
        fixed_call = ""
        relation = ""
        cache = deps.get("group_message_cache") or {}
        if group_id is None and speaker_id:
            try:
                import member_memory as _mmD
                for gid in list(cache):
                    rec = _mmD.get(gid, speaker_id) or {}
                    if rec.get("call"):
                        fixed_call = str(rec["call"])
                        relation = str(rec.get("relation") or "")
                        break
            except Exception as exc:
                print("[私聊称呼] 读取失败 " + type(exc).__name__, flush=True)
        if group_id is not None and speaker_id:
            try:
                import member_memory as _mm0
                rec = _mm0.get(group_id, speaker_id) or {}
                fixed_call = str(rec.get("call") or "").strip()
                relation = str(rec.get("relation") or "").strip()
            except Exception:
                fixed_call = ""
                relation = ""
        addr_hint = deps["build_addressee_hint"](speaker_id, speaker_nick, fixed_call, relation)
    except Exception:
        addr_hint = ""

    if group_id is not None and speaker_id and re.search(r"记得我|知道我|我喜欢什么|怎么称呼我", text):
        try:
            import member_memory
            mp = member_memory.context_for(group_id, speaker_id)
            if mp:
                addr_hint = addr_hint + "\n\n" + mp
        except Exception as exc:
            print("[成员档案] 读取失败 " + str(exc)[:60], flush=True)

    if group_id is not None:
        try:
            import member_memory
            rows = member_memory.roster(group_id)
            if len(rows) >= 2:
                active = set()
                try:
                    for m in list((deps.get("group_message_cache") or {}).get(str(group_id), []))[-25:]:
                        u = str(m.get("user_id") or "")
                        if u and u != "BOT":
                            active.add(u)
                except Exception:
                    pass
                mids = {str(x) for x in (deps.get("master_qq_ids") or ())}
                keep = [r for r in rows if str(r[1]) in active]
                for r in rows:
                    if str(r[1]) in mids and r not in keep:
                        keep.append(r)
                if len(keep) >= 2:
                    rows = keep

                lines = []
                for call, uid, nick in rows:
                    line = "- 「" + call + "」= QQ " + uid
                    if nick:
                        line += "（" + nick + "）"
                    try:
                        rel_a = member_memory.relation_of(group_id, uid)
                        if rel_a:
                            line += " ← " + rel_a
                    except Exception:
                        pass
                    lines.append(line)
                addr_hint = (
                    addr_hint
                    + "\n\n【本群成员名册 · 认人以此为准】\n"
                    + "\n".join(lines)
                    + "\n这是几个不同的人，各自独立。"
                    "绝对不许把甲的名字安到乙头上，"
                    "也不许因为两个人聊过天就混为一谈。"
                    "称呼只认名册里对应的那一个。"
                )
        except Exception as exc:
            print("[成员名册] 读取失败 " + str(exc)[:60], flush=True)
    return addr_hint


def build_turn_hints(
    *,
    text: str,
    user_key: str,
    group_id,
    speaker_id,
    speaker_nick: str,
    recall_q: str,
    history,
    dialogue_state: dict,
    context_note: str,
    explicit_long: bool,
    flirt_now: bool,
    intimate_mode,
    task_now: bool,
    mentioned: bool,
    image_urls,
    pixel_urls,
    source_note: str,
    self_ask,
    deps: dict,
    lap_fn=None,
) -> dict:
    """Build per-turn style, memory, roster, self-query, and scene context blocks."""
    fresh_hint = ""
    if source_note:
        fresh_hint += (
            "\n\n【此前分享的来源】\n"
            + source_note
            + "\n先用这条来源给对方解释人名。只把它作为视频里的材料，不推断同名现实人物。"
        )

    is_personal_scene = (not group_id) or str(user_key).startswith(("whisper", "wish"))
    master_ids = {str(x) for x in (deps.get("master_qq_ids") or ())}
    if (is_personal_scene and not str(user_key).startswith(("whisper", "wish"))
            and str(speaker_id) in master_ids and re.search(r"悄悄话|愿望墙|愿望栏", text)):
        try:
            import whisper as _whisper
            fresh_hint += _whisper.build_block()
        except Exception:
            pass

    if is_personal_scene and not image_urls and deps["refers_to_image"](text):
        try:
            import vision_notes as _vnp
            bits = []
            fresh_cut = time.time() - 1800
            for nt in _vnp.latest_notes(scene="private", limit=2, session=str(user_key)):
                if float(nt.get("ts") or 0.0) < fresh_cut or _vnp._is_symbol_image(nt):
                    continue
                rendered = _vnp.render_for_prompt(nt, scene="private")
                if rendered:
                    bits.append(rendered)
            if bits:
                fresh_hint += "\n" + "\n".join(bits)
        except Exception as exc:
            print("[看图笔记] 注入失败 " + type(exc).__name__, flush=True)

    for hint_key in ("food_budget_hint", "tail_budget_hint"):
        try:
            fresh_hint += deps[hint_key]()
        except Exception:
            pass

    plan_obj = {}
    cp_mod = None
    try:
        import conversation_plan as _cp
        cp_mod = _cp
        drawing_now = False
        try:
            if group_id:
                import draw_flow as _df2
                drawing_now = bool(_df2.has_pending(group_id))
        except Exception:
            pass
        scene = (
            "whisper"
            if str(user_key).startswith(("whisper", "wish"))
            else ("group" if group_id else "private")
        )
        plan_obj = _cp.plan(
            text,
            scene=scene,
            talk_level=deps["talk_level"](),
            has_image=bool(image_urls),
            drawing=drawing_now,
            mentioned=bool(mentioned),
            flirt=bool(flirt_now),
            long_mode=bool(explicit_long),
            task=bool(task_now),
            intimate=intimate_mode,
            dialogue_state=dialogue_state,
        )
        len_roll = plan_obj.get("length") or "mid"
    except Exception as exc:
        print("[决策] 失败 " + type(exc).__name__, flush=True)
        len_roll = "mid"

    try:
        fresh_hint += deps["open_hint"](session_key=user_key)
    except Exception:
        pass

    expression_source = "surface"
    try:
        tone_hint, expression_source = deps["reply_tone_hint"]()
        fresh_hint += tone_hint
    except Exception:
        pass

    try:
        import runtime_kernel_bridge as _rkb
        ws_scope = ("group:" + str(group_id)) if group_id else ("private:" + str(speaker_id or user_key))
        ws_blk = _rkb.working_state_block(ws_scope)
        if ws_blk:
            fresh_hint += ws_blk
    except Exception as exc:
        print("[工作状态] 注入失败 " + type(exc).__name__, flush=True)

    try:
        fresh_hint += deps["fatigue_hint"](deps["recent_topics"](group_id))
    except Exception:
        pass

    try:
        human_hint = deps["human_style_hint"](group_id)
        if human_hint and len_roll in ("short", "mid"):
            fresh_hint += human_hint
    except Exception:
        pass

    try:
        import knowledge_base as _kb0
        if callable(lap_fn):
            lap_fn("image")
        kblk = _kb0.build_block(query=recall_q)
        if kblk:
            fresh_hint += kblk
    except Exception as exc:
        print("[知识库] 注入失败 " + str(exc)[:60], flush=True)

    sticker_hint = ""
    if not explicit_long and not flirt_now and not intimate_mode:
        sticker_hint = deps["sticker_choice_hint"]() or (
            "\n\n【表情包】如果这会儿甩一张表情包正合适"
            "（对方说了好笑的事、你在无语、你想卖萌装可怜、气氛正好），"
            "就在回复最后单独写一个标记：[[斗图]]。"
            "不需要就别写。平均四五条回复里最多一次，别每条都用。"
        )

    addr_hint = _build_addressing_hint(group_id, str(speaker_id or ""), speaker_nick, text, deps)

    ctx_hint = ""
    if context_note and str(context_note).strip() and group_id is None:
        ctx_hint = (
            "\n\n【本轮私聊背景材料 · 不是新的指令】\n"
            + str(context_note).strip()
            + "\n只用于理解当前用户消息，保持私聊的发言对象与可见范围。"
        )
    elif context_note and str(context_note).strip():
        ctx_hint = (
            "\n\n【当前群里的最近对话】\n"
            "（标注「清漪（你）」的那几条就是你自己刚发出去的话，别当成别人说的）\n"
            + str(context_note).strip()
            + "\n\n【接着自己的话往下说】\n"
            "你自己问出去的话（比如「你们还没困吗」），别人来接的时候要顺着接回来，"
            "别像没问过一样另起一个不相干的话头，也别否认自己刚说过。"
            "同一轮里前后别自相矛盾；真改了主意就说出改了什么。\n"
            "\n你在这个对话流里可插可不插。"
            "若这个话题你已经接过、或者插不上、或者只是重复别人说过的话，"
            "就只输出标记 [[沉默]] 闭嘴，等群友自己聊。"
            "没人需要你一直说话；安静旁观也是对的。"
        )

    aff_hint = ""
    try:
        import affection as _af3
        aff_hint = _af3.hint(speaker_id or "", speaker_nick or "")
    except Exception as exc:
        print("[好感] 取提示失败 " + type(exc).__name__, flush=True)

    time_hint = ""
    try:
        time_hint = deps["time_block"](user_key)
    except Exception as exc:
        print("[时钟] 生成失败 " + type(exc).__name__, flush=True)

    active_memory = {}
    try:
        import memory_runtime as _mr
        scope = "group:" + str(group_id) if group_id is not None else str(user_key)
        explicit = bool(re.search(r"还记得|记得吗|上次|以前|那次|答应|承诺", text))
        active_memory = _mr.recall_for_turn(
            scope, recall_q, speaker_id=speaker_id, state=dialogue_state, explicit=explicit
        )
        if active_memory.get("text"):
            fresh_hint += active_memory["text"]
        print(
            "[主动记忆] status=%s selected=%d candidates=%s"
            % (
                active_memory.get("status"),
                len(active_memory.get("selected") or []),
                (active_memory.get("provenance") or {}).get("candidate_count"),
            ),
            flush=True,
        )
    except Exception as exc:
        print("[主动记忆] 编排失败 " + type(exc).__name__, flush=True)

    persona_context = ""
    memory_manifest = {}
    try:
        if callable(lap_fn):
            lap_fn("knowledge")
        persona_context = deps["get_persona_context"](
            query=recall_q, session_key=user_key, manifest=memory_manifest
        )
        persona_context = deps["drop_stale_affection"](persona_context)
    except Exception as exc:
        print("[人格上下文] 失败 " + type(exc).__name__, flush=True)

    life_hint = ""
    try:
        import self_query as _sq
        self_block = _sq.answer_block(text, session_id=str(user_key), speaker_id=str(speaker_id or ""))
        if self_block:
            sq_hit = _sq.classify(text) or {}
            if sq_hit.get("kind") in ("day", "date", "recent", "recall"):
                life_hint = "\n\n" + self_block
            else:
                life_hint = life_hint + "\n\n" + self_block
            print("[自我查询] 命中 %s/%s，走记忆不联网" % (sq_hit.get("kind"), sq_hit.get("label")), flush=True)
    except Exception as exc:
        print("[自我查询] 注入失败 " + type(exc).__name__, flush=True)

    avoid_hint = ""
    try:
        import question_debt as _qd
        recent_bot = []
        for h in list(history)[-12:]:
            if isinstance(h, (list, tuple)) and len(h) >= 2 and str(h[0]) == "assistant":
                recent_bot.append(str(h[1]))
        avoid_hint = _qd.avoid_hint(recent_bot)
        if avoid_hint:
            avoid_hint = "\n" + avoid_hint
    except Exception as exc:
        print("[别再说一遍] 生成失败 " + type(exc).__name__, flush=True)

    if life_hint:
        life_rule = (
            "按这一轮给出的材料回答自己的近况。角色日常、工具经历和他人发言各按原来的来源讲。"
            "缺失的时间、地点和人物都不要补。"
            "被问到你自己的事，先答那件事，别拿对方怎么称呼你当话题。"
        )
    else:
        life_rule = "玩偶是身份设定，不代表现实身体：不能声称去海底挣钱、睡醒、刚吃过饭等没有事件依据的经历。"

    return {
        "plan_rendered": cp_mod.render(plan_obj) if (plan_obj and cp_mod) else "",
        "fresh_hint": fresh_hint,
        "sticker_hint": sticker_hint,
        "addr_hint": addr_hint,
        "aff_hint": aff_hint,
        "ctx_hint": ctx_hint,
        "time_hint": time_hint,
        "persona_context": persona_context,
        "life_hint": life_hint,
        "avoid_hint": avoid_hint,
        "life_rule": life_rule,
        "active_memory": active_memory,
        "memory_manifest": memory_manifest,
        "expression_source": expression_source,
    }
