"""Resolve image references and speaker attribution in chat turns."""
import re


# ===== 夸奖主语判定：夸的是画，不是你 =====
# 典型错位：「你画的鲸鱼好可爱」→ 她回「主人夸我可爱，尾巴翘到天上」。
# 主语其实是那张画，不是她的本体。这里专门拦一下。
_ART_REF = re.compile(
    r"画(里|上|中|面的|出来的|得|的)|这[张幅]|那[张幅]|图(里|中)"
    r"|你画的|我画的|画的(那个|这|鲸|猫|狗|人)"
    r"|再[^，。！？,.!?]{0,3}(圆|胖|大|小|细|长|短|翘|粗)"
)
_ART_PRAISE = re.compile(r"可爱|好看|漂亮|不错|棒|厉害|萌|美|帅|满意|挺好|可以啊|绝了")
_ART_MODIFY = re.compile(
    r"再[^，。！？,.!?]{0,3}(圆|胖|大|小|细|长|短|翘|粗)"
    r"|改|修|调|换|去掉|加上|是不是|要不要|该不该"
)


def _art_subject_hint(text):
    """对方在聊画的时候，明确告诉她是画，不是她本体。"""
    t = str(text or "").strip()
    if not t:
        return ""
    if not _ART_REF.search(t):
        return ""
    praisy = bool(_ART_PRAISE.search(t))
    modifying = bool(_ART_MODIFY.search(t))

    if praisy and modifying:
        return (
            "\n\n【这句话的主语 · 关键】\n"
            "对方说的是**画那幅画**，既在夸画、也在商量怎么改。\n"
            "- 不是在夸你本体，别接「主人夸我可爱」这类话。\n"
            "- 先把话接在画上：哪里画得好、要不要按他说的改。\n"
            "- 改不改可以自己拿主张，但要谈画本身。\n"
        )
    if praisy:
        return (
            "\n\n【这句话的主语 · 关键】\n"
            "对方夸的是**那张画**（作品），不是在夸你这个人可爱。\n"
            "- 别把夸奖揽到自己身上，别回「夸我可爱」这种。\n"
            "- 要接在画上：得意一下画功、说哪一笔自己满意、或者反过来挑刺。\n"
        )
    if modifying:
        return (
            "\n\n【这句话的主语 · 关键】\n"
            "对方在商量**怎么改那张画**。\n"
            "- 直接回应改法：要不要改、改成什么样、改完大概什么效果。\n"
            "- 别岔到别的话题上去。\n"
        )
    return (
        "\n\n【这句话的主语】\n"
        "对方聊的是**画**，回应落在画上。\n"
    )


# ===== 纠正 / 归因：错在谁身上，话是在说谁 =====
# 现场（2026-11-11 13:39 私聊）：
#   主人「又要去上课了吗呜呜呜」→ 她「啧，又逃课？」（替他编出没说过的事）
#   主人「我没说要逃课呀，在去上课的路上」→ 她「哎呀，冤枉我了……」
# 错的人是她，她却把自己写成了被冤枉的那个。跟图/夸奖那类主语错位是同一族。
_CORRECTION_RE = re.compile(
    r"我没(说|要|讲|有|让|叫)|我没[^，。！？!?]{0,4}(呀|啊|哦|啦)"
    r"|别乱说|谁说的|我什么时候(说|讲|要)"
    r"|你(冤枉|错怪|误会)我|我不是那个意思"
    r"|我明明(只是|就是|在|是)")
# 「要去上课/上班」+ 不情愿，但没有逃/旷/翘/迟到 —— 只是日常，不是违纪。
_ROUTINE_RE = re.compile(r"上课|上班|上学|早起|考试|开会|打卡|赶车|通勤")
_UNWILLING_RE = re.compile(r"呜呜|嘤|唉|好累|好困|不想|烦|又要|救命")
_SKIP_ACT_RE = re.compile(r"逃课|逃学|旷课|翘课|迟到|请假|摸鱼")
# 「冤枉」的宾语写成了她自己。前面带「你」的（你冤枉我了）不改，硬改会变成病句。
_SELF_WRONGED_RE = re.compile(r"(?<!你)(?:冤枉|错怪)\s*(?:我|我)(?!你)(?:了)?")


def _attribution_hint(text):
    """把「谁错了、他在说谁」直接讲明白，省得她靠猜。"""
    t = str(text or "").strip()
    if not t:
        return ""
    if _CORRECTION_RE.search(t):
        return (
            "\n\n【他在纠正你 · 关键】\n"
            "这句话是在说「你刚才说错了」。错的人是你，不是他。\n"
            "- 先认：说「是我错怪你了」「冤枉你了」；"
            "不许说「冤枉我了」——那是把错推回给他。\n"
            "- 不要再坚持刚才那句，也别替他补新细节。\n"
            "- 认完就翻篇，接着他眼下的事（路上/上课）说一句。\n"
        )
    if _ROUTINE_RE.search(t) and _UNWILLING_RE.search(t) and not _SKIP_ACT_RE.search(t):
        return (
            "\n\n【只按他说的接 · 关键】\n"
            "他只说了要去上课/上班、有点不情愿，没说自己逃课、旷课、迟到。\n"
            "- 别替他编出没说过的行为，别问「又逃课？」。\n"
            "- 顺着那点不情愿接：哄一句、催一句、吐槽一句都行。\n"
        )
    return ""


def _fix_self_other_inversion(answer, user_text):
    """她在被纠正时把自己写成「被冤枉」的那个，把主语掰回来。

    只在对方明确纠正她的那一轮、且原句没把「你」当主语时才动 ——
    这是唯一能确定「错在她」的语境，其余情况一个字都不改。
    """
    if answer is None:
        return answer
    a = str(answer)
    if not a or not _CORRECTION_RE.search(str(user_text or "")):
        return answer
    if not _SELF_WRONGED_RE.search(a):
        return answer

    def _repl(m):
        return "冤枉你了" if m.group(0).startswith("冤枉") else "错怪你了"

    fixed = _SELF_WRONGED_RE.sub(_repl, a)
    print("[归因纠正] %r → %r" % (a[:40], fixed[:40]), flush=True)
    return fixed


_IMAGE_DENIAL_RE = re.compile(
    r"(?:没|没有|并未|并没|哪有|什么时候|根本没|压根没).{0,6}(?:发|给|晒|拍|传).{0,5}(?:图|照片|截图|表情)"
)
_PLACEHOLDER_RE = re.compile(r"\[(?:图片|表情|动画表情|语音|聊天记录|视频|文件|卡片消息)\]")


_IMAGE_QUESTION = re.compile(
    r"这.*图|这个.*图|这张.*图|上.*图|刚.*图"
    r"|图.*什么|图片.*什么|截图.*什么|影像.*为何|此影像"
    r"|观见.*影像|描述.*图|描述.*影像|看.*图|看看.*图"
    r"|看下.*图|看一下.*图|看.*这个|看.*这是|这是.*干嘛"
    r"|这是.*什么|这里面.*什么|里面.*什么|识别.*图|读.*图"
    r"|认.*图|画面.*什么|画面.*内容"
)


def image_reference_intent(text):
    """
    判断用户这句话是不是在问图片/截图/影像。
    不再只靠单个“图”字，避免“现在可以读图了”这种陈述句误触发。
    """
    t = (text or "").strip()
    plain = _PLACEHOLDER_RE.sub("", t).strip()
    if not plain or _IMAGE_DENIAL_RE.search(plain):
        return False

    if _IMAGE_QUESTION.search(t):
        return True

    # 一些短句直接认为是在问图
    exact_like = [
        "看图", "读图", "识图", "这图", "上图",
        "这是什么图", "这图是什么", "图里有什么",
        "这张图里有什么", "这是在干嘛", "这是什么",
    ]

    return any(k in t for k in exact_like)



_IMAGE_REF_RE = re.compile(r"图|截图|照片|你看|看这|看看这|那张|刚那|算不算|认得|拍")


def _refers_to_image(text):
    """这句短话是不是在指刚才那张图。

    只在短句上判断（太长的句子自己就有完整意思，不该被一张旧图带偏），
    这是「你看 → 继承上一张截图」那条链路的开关。
    """
    t = str(text or "").strip()
    plain = _PLACEHOLDER_RE.sub("", t).strip()
    if not plain or len(plain) > 24 or _IMAGE_DENIAL_RE.search(plain):
        return False
    return bool(_IMAGE_REF_RE.search(plain))
