"""Compose the user-facing request in stable prompt layer order."""


def compose_user_prompt(*, persona, speaker, text, plan="", addressing=(), scene=(),
                        evidence=(), style=(), memory=(), experience_rule=""):
    name, persona_name, display_name = persona
    speaker_id, speaker_nick = speaker
    return (
        f"请严格按照「{name}」（也叫{persona_name}、{display_name}）的人物设定回答。"
        "不要提 BOOTSTRAP、IDENTITY、USER、SOUL、OpenClaw、模型、工作区初始化。"
        + plan
        + "\n\n" + "".join(addressing)
        + "".join(scene)
        + "".join(evidence)
        + "".join(style)
        + "".join(memory)
        + "\n\n【当前这条消息】说话人QQ=" + str(speaker_id or "未知")
        + "；昵称=" + str(speaker_nick or "未知")
        + "。你要回应的是下面这条，不要复读对方的话，也不要顺着无关的旧话题接。"
        + "涉及陌生作品/节目时，没查证就不要装作看过；被纠正后承认不确定而非‘哦那个啊’。"
        + "先答眼前的问题；有两件事就分别接住。对方在纠正你时，先弄清楚哪一点说错了。"
        + "日常寒暄简短自然，需要时再追问。别用固定口头禅起手，也别把第三方的话题套到自己身上。"
        + experience_rule
        + "\n用户消息：" + text
    )



_GROUP_BURST_STYLE = (
    "\n\n【群聊轻互动】\n"
    "接当前这句话就好，通常一句，两句足够。只有对方也在接这个话题时才顺着开玩笑。"
    "允许打趣、害羞或转开话题。别写肢体动作旁白、别替对方作决定、别把普通对话升级成露骨内容。"
    "只输出要发的文字，每行一条，不用编号。"
)

_LIFE_QUERY_STYLE = ("\n【本轮指令 · 优先级高于说话风格】"
               "对方在问你自己的经历。直接用后面给出的生活记录回答，"
               "先说做了什么再补一句感受；不要拿对方怎么称呼你当话题，"
               "不要联网，不要说「我查一下」「没记录」。")


def prepare_system_messages(make_system, text, *, group, speaker_sex, task,
                            explicit_long, long_style, self_query,
                            wants_group_burst, style_policy):
    """Build stable and turn-specific system layers for this reply."""
    import style_engine

    try:
        chat_style = style_engine.build_style_block(mode="chat")
    except Exception as exc:
        print(f"[文风注入失败] {exc}", flush=True)
        chat_style = ""
    system = make_system()
    if chat_style:
        system += "\n" + chat_style

    extras = []
    if explicit_long and long_style:
        try:
            extras.append("\n" + style_engine.build_style_block(mode="long", delta_only=True))
        except Exception as exc:
            print("[长文文风] 注入失败 " + type(exc).__name__, flush=True)

    intimate_mode = ""
    group_burst = False
    if not group and not task:
        try:
            import intimacy_mode
            decision = intimacy_mode.assess(text, sex=speaker_sex, is_private=True)
            intimate_mode = str(decision.get("mode") or "")
            if intimate_mode:
                print("[亲密模式] %s · 触发词=%s · 说话人性别=%s"
                      % (intimate_mode, str(decision.get("matched") or "")[:16],
                         str(speaker_sex or "unknown")), flush=True)
                extras.append(intimacy_mode.build_prompt(intimate_mode, str(decision.get("tone") or "")))
        except Exception as exc:
            print("[亲密模式] 注入失败 " + type(exc).__name__, flush=True)
    if group and not task:
        try:
            if wants_group_burst(text) and style_policy().get("flirt_enabled", True) is not False:
                style = style_engine.build_flirt_block()
                if style:
                    group_burst = True
                    extras.extend(("\n" + style, _GROUP_BURST_STYLE))
                    print("[暧昧模式] 已注入合规写法 (%d 字) · 多句输出" % len(style), flush=True)
        except Exception as exc:
            print("[暧昧模式注入失败] " + str(exc)[:100], flush=True)

    if self_query and self_query.get("kind") in ("day", "date", "recent", "recall"):
        extras.append(_LIFE_QUERY_STYLE)
    messages = [{"role": "system", "content": system}]
    extra = "".join(extras).strip()
    if extra:
        messages.append({"role": "system", "content": extra})
    return messages, intimate_mode, group_burst
