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
        + "说话像真人在聊天，不要每句都用「笨蛋主人，本鱼…」或「哼，本鱼…」起手，也不要强行把别人聊的图、宠物或第三方话题往自己身上套。"
        + experience_rule
        + "\n用户消息：" + text
    )



_GROUP_BURST_STYLE = (
    "\n\n【本轮输出格式 · 仅当裁决决定本轮要接时执行】\n"
    "把这段回应拆成 6 到 9 条短消息，一行一条，按下面的职能推进：\n"
    "① 接住话头：别急着应允，先不情不愿地抬个眼、岔半句；\n"
    "② 试探：一句话把球推回去，让对方自己接；\n"
    "③④ 逼近：写一个小动作（拢头发、凑近半寸、指尖停在半空），镜头停在动作前一寸；\n"
    "⑤⑥ 反应：她自己的失控——手不知往哪放、声音变调、视线躲开；\n"
    "⑦ 留钩子：一句说完让人还想再问一句的话。\n"
    "【硬性要求 · 违反就重写】\n"
    "- 不许每条都以\"主人\"开头，全篇最多两条带称呼；\n"
    "- 不许逐条播报身体状态。心跳加速、尾巴卷紧、耳尖发红这类，全篇最多出现一次；\n"
    "- 不许写成清单或排比，要像真人在对话里一点点越界；\n"
    "- 每条 12 到 40 字，长短错落，别都一样长；\n"
    "- 只输出这些消息本身，一行一条，不要编号、不要引号、不要解释。\n"
    "- 严守上面的红线：写反应和感官，不写过程，不性化部位。\n"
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
