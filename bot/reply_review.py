"""Review a draft against conversation evidence and recent utterances."""
import re

from reply_text import _is_silence, _transcript_echo


async def repair_claims(answer, state, messages, *, call_model, long_output=False):
    if state and not long_output:
        try:
            import claim_check as _cc_pre
            import conversation_state as _cs_review
            _context_text = _cs_review.render_context(state)
            _verdict = _cc_pre.cross_check(answer, _context_text, state)
            import dialogue_semantics as _ds
            _semantic = (await _ds.review(answer,state,call_model)
                         if _ds.needs_review(answer,state) else {})
            _semantic_bad = _semantic.get('response_verdict') in ('contradicted','unsupported')
            if _verdict.get('issues') or _semantic_bad:
                _rev = await call_model(
                    messages + [{"role":"assistant","content":str(answer)},
                                {"role":"user","content":
                                 "上一稿的说话人归属或事实无依据。只保留原事件支持的内容，"
                                 "按本轮纠错要求重说；不要新增经历，不要继续指责对方。"}],
                    max_tokens=400,timeout=30,chat_fast=True,internal=True)
                _second = _cc_pre.cross_check(_rev, _context_text, state)
                if _semantic_bad:
                    _semantic_second = await _ds.review(_rev,state,call_model)
                    if _semantic_second.get('response_verdict') != 'supported':
                        _second['text']=''
                answer = _second["text"] or "[[沉默]]"
                print("[归属复核] issues=%s repaired=%s" %
                      (",".join(_verdict["issues"]), bool(_second["text"])), flush=True)
        except Exception as exc:
            print("[归属复核] 失败 " + type(exc).__name__, flush=True)
    return answer


async def repair_transcript(answer, text, messages, recent_human, recent_bot, names, *,
                            call_model, long_output=False):
    # 聊天记录格式不是回复格式：生产事故里她把
    # 「[16:45:51] 阿丙: 把你从卫上顶下来嘛」整行当自己的话发了出去。
    # 先剥前缀；如果剥完就是别人原话，重写一次，仍复读就沉默。
    try:
        _echo, _clean, _why = _transcript_echo(answer, text, recent_human,
                                               recent_bot, names)
        if _echo and not long_output:
            print("[复读拦截] %s：%r" % (_why, str(answer)[:48]), flush=True)
            _rev = await call_model(
                messages + [{"role": "assistant", "content": answer},
                            {"role": "user", "content":
                             "你刚才那句是在复读聊天记录或别人的原话（%s）。"
                             "不要时间戳、不要「名字:」前缀、不要照抄对方。"
                             "用你自己的话回应眼前这句；没有新内容就输出 [[沉默]]。" % _why}],
                max_tokens=400, timeout=30, chat_fast=True, internal=True)
            _rev = str(_rev or "").strip()
            _echo2, _clean2, _why2 = _transcript_echo(_rev, text, recent_human,
                                                     recent_bot, names)
            answer = "[[沉默]]" if (_echo2 or not _rev) else _clean2
        elif _clean != str(answer or "").strip():
            print("[格式清理] 去掉聊天记录前缀：%r" % str(answer)[:40], flush=True)
            answer = _clean
    except Exception as _ee:
        print("[复读拦截] 自身失败 " + type(_ee).__name__, flush=True)
    return answer


async def novel_answer(answer, text, previous, messages, *, call_model, long_output=False):
    import conversation_plan as cp
    answer = str(answer or "").strip()
    if not long_output:
        trimmed = cp.trim_repeated_opener(answer, previous)
        if trimmed != answer:
            print("[上下文去重] 移除已送达的完整起手，保留本轮新内容", flush=True)
            answer = trimmed
    echo = re.sub(r"[\W_]+", "", answer) == re.sub(r"[\W_]+", "", str(text))
    if not answer or _is_silence(answer) or not (cp.repeat_reply(answer, previous) or (echo and len(answer) > 8)):
        return answer
    # 把「她刚说过的开头」原样列出来。只说「重复了」不给材料，
    # 模型会换三个字又把同一句术发出去（生产实测 23:49 就是这么复读的）。
    bubbles = []
    for item in (previous if isinstance(previous, (list, tuple)) else [previous]):
        for line in str(item or "").splitlines():
            line = line.strip()
            if line and line not in bubbles:
                bubbles.append(line)
    used = "、".join("「%s」" % x[:14] for x in bubbles[-6:])
    print("[回复去重] 与已说过的重复，重写：%s" % answer[:30], flush=True)
    revised = await call_model(
        messages + [{"role": "assistant", "content": answer}, {"role": "user", "content":
            "这句「%s」你已经说过，不能再发。已经用过的开头别再用作开头：%s。"
            "回应当前这句的新意，别只换语气词或再描述图片；"
            "没有新内容就输出 [[沉默]]。以当前用户的请求和新信息为准，不能重演旧一轮。"
            % (answer[:40], used or "（无）")}],
        max_tokens=800, timeout=30, chat_fast=True, internal=True)
    revised = str(revised or "").strip()
    if cp.repeat_reply(revised, previous) or revised == str(text).strip():
        print("[回复去重] 重答仍重复，放弃发送", flush=True)
        return "[[沉默]]"
    return revised


def guard_experience(answer, text, history, *, session, speaker_id, include_life=False):
    # ── 表达守卫：来源 / 归属 / 重复追问 ──
    # 放在这里而不是更后面，是因为它只做「删无据分句 / 改回自己的梗 / 去掉刚问过的
    # 追问」这三件能用代码判的事，不调模型、不加延迟；改完才是最终要发的那句话。
    # 它不写任何事实、不裁决行动，失败一律退回原文。
    try:
        import response_guards
        turns = []
        for _h in list(history)[-16:]:
            if isinstance(_h, (list, tuple)) and len(_h) >= 2:
                _h_role, _h_text = str(_h[0]), str(_h[1])
            elif isinstance(_h, dict):
                _h_role, _h_text = str(_h.get("role") or ""), str(_h.get("content") or "")
            else:
                continue
            turns.append({"speaker_id": "BOT" if _h_role == "assistant" else "U",
                             "text": _h_text, "at": 0.0})
        capsule = []
        try:
            import life_line
            if include_life:
                capsule.extend(life_line.supports(limit=3, days=1, session_id=session))
        except Exception:
            pass
        try:
            import source_envelope
            # 对方说过的话、她自己说过的话：只支撑「说过」这件事，不支撑外部事实。
            capsule.append(source_envelope.support("turn:" + str(speaker_id or "u"),
                                           "user_statement",
                                           allows=("conversation_fact",)))
            capsule.append(source_envelope.support("self:said", "assistant_claim",
                                           allows=("conversation_fact",)))
        except Exception:
            pass
        recent = []
        for _h in list(history)[-12:]:
            if isinstance(_h, (list, tuple)) and len(_h) >= 2 and str(_h[0]) == "assistant":
                recent.append(str(_h[1]))
        answer, report = response_guards.apply(
            answer, user_text=text, turns=turns, capsule=capsule,
            recent_replies=recent)
        if report.get("verdict") not in (None, "accept"):
            print("[表达守卫] %s %s" % (
                report.get("verdict"),
                str([i.get("code") for i in report.get("issues") or []])), flush=True)
    except Exception as _gx:
        print("[表达守卫] 跳过 " + type(_gx).__name__, flush=True)

    return answer
